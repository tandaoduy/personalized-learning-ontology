"""Versioned, auditable ontology administration for the Training Office role."""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import threading
from tempfile import NamedTemporaryFile
from types import SimpleNamespace
import unicodedata

from rdflib import Graph, Literal, Namespace, RDF, RDFS, URIRef, OWL

from backend.app.services.recommendation.constants import (
    ENGLISH_COURSE_CREDITS, ENGLISH_COURSES, EQUIVALENT_COURSES, NON_GPA_ONE_CREDIT_COURSES,
    NON_GPA_ONE_CREDIT_REGISTRATION_CREDIT, PHYSICAL_EDUCATION_REGISTRATION_CREDIT, PROGRAM_DISPLAY_CREDITS,
    is_excluded_from_accumulation,
)
from backend.app.services.ontology_version_store import DEFAULT_MAX_VERSIONS, OntologyVersionStore
from backend.app.services.source_lock import exclusive_source_lock

BASE = Namespace("http://www.semanticweb.org/henrydao/ontologies/2025/7/TrainingProgramOntology#")

UNSET = object()  # "không gửi trường này" khác với "xóa giá trị"
# Danh mục dùng thống nhất trong toàn dự án (học phần và CTĐT): giá trị lưu ontology -> nhãn tiếng Anh.
LEVELS = {"Đại học": "Undergraduate", "Sau đại học": "Postgraduate"}          # trình độ đào tạo
# Mức độ của chuẩn đầu ra học phần (CLO) theo thang Bloom, đúng cách ghi trong đề cương chi tiết.
CLO_LEVELS = ("Biết", "Nhớ", "Hiểu", "Vận dụng", "Phân tích", "Đánh giá", "Sáng tạo")
MAX_COURSE_DESCRIPTION, MAX_OUTCOMES, MAX_OUTCOME_TEXT = 5000, 20, 1000
# Khai báo schema cho mô tả học phần và CLO: (tên, loại). Dùng cho cả lúc lưu học phần lẫn ensure_course_text_schema.
COURSE_TEXT_SCHEMA = (("courseDescription", "DatatypeProperty"), ("cloLabel", "DatatypeProperty"),
                      ("cloText", "DatatypeProperty"), ("cloOrder", "DatatypeProperty"),
                      ("cloLevel", "DatatypeProperty"), ("hasLearningOutcome", "ObjectProperty"),
                      ("CourseLearningOutcome", "Class"))
STUDY_MODES = {"Chính quy": "Full time", "Vừa làm vừa học": "Part time"}      # hình thức đào tạo
# Đơn vị quản lý học phần: (id, tên, loại, đơn vị cha). Thứ tự là thứ tự hiển thị.
UNITS = [
    ("KhoaCNTT", "Khoa Công nghệ Thông tin", "Faculty", None),
    ("KhoaDuLich", "Khoa Du lịch", "Faculty", None),
    ("KhoaNgoaiNgu", "Khoa Ngoại ngữ", "Faculty", None),
    ("KhoaKHXHNV", "Khoa Khoa học Xã hội và Nhân văn", "Faculty", None),
    ("TrungTamTDTT", "Trung tâm Thể dục và Thể thao", "Center", None),
    ("TrungTamGDQPAN", "Trung tâm Giáo dục Quốc phòng và An ninh", "Center", None),
    ("TruongThuySan", "Trường Thủy sản và Khoa học sự sống", "School", None),
    ("TruongKTCN", "Trường Kỹ thuật và Công nghệ", "School", None),
    ("TruongKTKD", "Trường Kinh tế và Kinh doanh", "School", None),
    ("TrungTamDMST", "Trung tâm Đổi mới sáng tạo", "Center", None),
    ("BoMonToan", "Bộ môn Toán", "Department", "TruongKTCN"),
    ("BoMonVatLy", "Bộ môn Vật lý", "Department", "TruongKTCN"),
    ("KhoaCoKhi", "Khoa Cơ khí", "Faculty", "TruongKTCN"),
    ("KhoaKTNangLuong", "Khoa Kỹ thuật Năng lượng", "Faculty", "TruongKTCN"),
    ("KhoaKTBien", "Khoa Kỹ thuật Biển", "Faculty", "TruongKTCN"),
    ("KhoaDongLucOto", "Khoa Động lực và Ô tô", "Faculty", "TruongKTCN"),
    ("KhoaXayDung", "Khoa Xây dựng", "Faculty", "TruongKTCN"),
    ("KhoaDienDienTu", "Khoa Điện và Điện tử", "Faculty", "TruongKTCN"),
    ("KhoaKinhTe", "Khoa Kinh tế", "Faculty", "TruongKTKD"),
    ("KhoaKinhDoanh", "Khoa Kinh doanh", "Faculty", "TruongKTKD"),
    ("KhoaKeToanKiemToan", "Khoa Kế toán và Kiểm toán", "Faculty", "TruongKTKD"),
    ("KhoaTaiChinhNganHang", "Khoa Tài chính và Ngân hàng", "Faculty", "TruongKTKD"),
    ("KhoaKHThuySan", "Khoa Khoa học Thủy sản", "Faculty", "TruongThuySan"),
    ("KhoaNuoiTrongThuySan", "Khoa Nuôi trồng Thủy sản", "Faculty", "TruongThuySan"),
    ("KhoaCNSinhHoc", "Khoa Công nghệ Sinh học", "Faculty", "TruongThuySan"),
    ("KhoaCNThucPham", "Khoa Công nghệ Thực phẩm", "Faculty", "TruongThuySan"),
    ("KhoaKTHoaHocMoiTruong", "Khoa Kỹ thuật Hóa học và Môi trường", "Faculty", "TruongThuySan"),
    ("BoMonLyLuanChinhTri", "Bộ môn Lý luận chính trị", "Department", "KhoaKHXHNV"),
    ("BoMonKHXHNV", "Bộ môn Khoa học xã hội và nhân văn", "Department", "KhoaKHXHNV"),
    ("KhoaHocXHNV", "Khoa học xã hội và nhân văn", "Department", "KhoaKHXHNV"),
]


class TrainingOfficeService:
    def __init__(self, ontology_path: str | Path, data_dir: str | Path, artifact_dir: str | Path,
                 max_versions: int = DEFAULT_MAX_VERSIONS):
        self.ontology_path = Path(ontology_path).resolve()
        self.data_dir = Path(data_dir).resolve()
        self.versions = OntologyVersionStore(Path(artifact_dir).resolve() / "ontology_versions.sqlite3", max_versions)
        # Nơi lưu cũ, mỗi bản một file .rdf: chỉ còn đọc, xem scripts/migrate_ontology_versions.py.
        self.legacy_version_dir = Path(artifact_dir).resolve() / "ontology_versions"
        self.assignment_path = self.data_dir / "advisor_class_assignments.json"
        self.audit_path = self.data_dir / "training_office_audit.json"
        self.class_registry_path = self.data_dir / "academic_classes.json"
        self.course_catalog_path = self.data_dir / "course_catalog.json"
        self._graph_cache = None
        self._course_cache = None
        self._graph_lock = threading.Lock()

    def _json(self, path: Path, default):
        if not path.exists(): return default
        return json.loads(path.read_text(encoding="utf-8"))

    def _write_json(self, path: Path, value) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")

    def _hash(self) -> str:
        return "sha256:" + sha256(self.ontology_path.read_bytes()).hexdigest()

    def _graph(self) -> Graph:
        # The ontology is ~35 MB; parsing it for every click made course lookup unusable.
        # It is invalidated only after this service publishes an ontology update.
        if self._graph_cache is None:
            with self._graph_lock:  # warm-up thread and a request must not parse twice
                if self._graph_cache is None:
                    from backend.app.services.graph_cache import load_graph
                    self._graph_cache = load_graph(self.ontology_path)
        return self._graph_cache

    def warm_up(self) -> None:
        """Parse the ontology in the background so the first save is as fast as the later ones."""
        threading.Thread(target=self._graph, daemon=True, name="ontology-warmup").start()

    def _course(self, graph: Graph, code: str) -> URIRef:
        code = str(code or "").strip().upper()
        matches = list(graph.subjects(BASE.courseCode, Literal(code)))
        if len(matches) != 1 or not isinstance(matches[0], URIRef):
            raise ValueError(f"COURSE_NOT_FOUND_OR_AMBIGUOUS:{code}")
        return matches[0]

    def _program(self, graph: Graph, program_id: str) -> URIRef:
        """Resolve both legacy `TrainingProgram_<id>` and ontology-native IDs."""
        key = str(program_id or "").strip()
        for node in (BASE[key], BASE["TrainingProgram_" + key]):
            if (node, RDF.type, BASE.TrainingProgram) in graph:
                return node
        matches = [node for node in graph.subjects(BASE.programCode, Literal(key))
                   if (node, RDF.type, BASE.TrainingProgram) in graph]
        if len(matches) == 1:
            return matches[0]
        raise ValueError("PROGRAM_NOT_FOUND")

    def _replace_ontology(self, data: bytes) -> tuple[str, str]:
        """Sao lưu bản đang dùng rồi thay bằng `data`; trả về (hash trước khi thay, mã bản sao lưu).
        Sao lưu lỗi thì ontology giữ nguyên."""
        with exclusive_source_lock(self.ontology_path):
            current = self.ontology_path.read_bytes()
            digest = sha256(current).hexdigest()
            version_id = f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}_{digest}"
            self.versions.put(version_id, current)
            with NamedTemporaryFile(dir=self.ontology_path.parent, delete=False) as handle:
                handle.write(data); temp = Path(handle.name)
            os.replace(temp, self.ontology_path)
        return "sha256:" + digest, version_id

    def _publish(self, graph: Graph, actor: str, action: str, payload: dict) -> dict:
        # The graph came from a successful parse, so its own serialisation is well-formed;
        # skipping the re-parse saves several seconds per save (the backup keeps the previous file).
        data = graph.serialize(format="xml", encoding="utf-8")
        before, backup = self._replace_ontology(data)
        after = self._hash()
        self._graph_cache = graph
        self._course_cache = None
        record = {"at": datetime.now(timezone.utc).isoformat(), "actor": actor, "action": action,
                  "before_hash": before, "after_hash": after, "backup": backup, "payload": payload}
        audit = self._json(self.audit_path, [])
        audit.append(record); self._write_json(self.audit_path, audit)
        return record

    def list_relations(self) -> list[dict]:
        graph = self._graph(); rows = []
        for course in graph.subjects(BASE.courseCode, None):
            code = str(graph.value(course, BASE.courseCode) or "").strip().upper()
            for predicate, kind in ((BASE.hasPrerequisiteCourse, "prerequisite"), (BASE.corequisiteWith, "corequisite")):
                for target in graph.objects(course, predicate):
                    target_code = str(graph.value(target, BASE.courseCode) or "").strip().upper()
                    if code and target_code: rows.append({"type": kind, "course_code": code, "related_course_code": target_code})
        return sorted(rows, key=lambda item: (item["type"], item["course_code"], item["related_course_code"]))

    def list_courses(self) -> list[dict]:
        if self._course_cache is not None:
            return self._course_cache
        # This compact catalog avoids parsing the 35 MB RDF/XML document during a search.
        # It is refreshed whenever a course is saved below.
        cached = self._json(self.course_catalog_path, []) if self.course_catalog_path.exists() else []
        # Chỉ mục cũ thiếu các trường này thì dựng lại một lần từ ontology.
        if cached and all("program_credits" in row and "excluded_from_accumulation" in row for row in cached):
            self._course_cache = cached
            return self._course_cache
        previous = {row.get("code"): row for row in cached}
        graph = self._graph()
        rows = []
        for course in graph.subjects(BASE.courseCode, None):
            code = str(graph.value(course, BASE.courseCode) or "").strip().upper()
            if code:
                rows.append({**previous.get(code, {}), "code": code, "name": str(graph.value(course, BASE.courseName) or "").strip(),
                             "credits": float(graph.value(course, BASE.credit) or 0),
                             "program_credits": self._program_credit(graph, course),
                             "excluded_from_accumulation": self._excluded_from_accumulation(graph, course),
                             "archived": str(graph.value(course, BASE.isArchived) or "false").lower() == "true"})
        self._course_cache = sorted(rows, key=lambda item: item["code"])
        self._write_json(self.course_catalog_path, self._course_cache)
        return self._course_cache

    @staticmethod
    def _program_credit(graph: Graph, course) -> float:
        """Tín chỉ của học phần trong khung CTĐT.

        Ontology ghi 0 TC cho GDTC, GDQP-AN và Nhập môn ngành (không tính GPA/tích lũy);
        trong khung CTĐT các học phần này vẫn mang số tín chỉ vốn có của chúng.
        """
        credit = float(graph.value(course, BASE.credit) or 0)
        if credit > 0:
            return credit
        stored = graph.value(course, BASE.programCredit)
        if stored is not None:
            return float(stored)
        code = str(graph.value(course, BASE.courseCode) or "").strip().upper()
        if code in PROGRAM_DISPLAY_CREDITS:
            return float(PROGRAM_DISPLAY_CREDITS[code])
        if (course, RDF.type, BASE.PhysicalEducationCourse) in graph:
            return float(PHYSICAL_EDUCATION_REGISTRATION_CREDIT)
        return credit

    @staticmethod
    def _excluded_from_accumulation(graph: Graph, course) -> bool:
        return is_excluded_from_accumulation(
            graph.value(course, BASE.courseCode), (course, RDF.type, BASE.PhysicalEducationCourse) in graph,
            graph.value(course, BASE.excludedFromAccumulation))

    def excluded_from_accumulation(self, course_code: str) -> bool:
        graph = self._graph()
        return self._excluded_from_accumulation(graph, self._course(graph, course_code))

    def accumulation_catalog(self) -> dict[str, dict]:
        """Tín chỉ và cờ không tính tích lũy của mọi học phần, đọc từ ontology mới nhất.

        Dùng khi tính lại hồ sơ ngay sau khi lưu học phần: lúc đó engine chưa nạp lại ontology.
        Tín chỉ đăng ký theo cùng hằng số với engine (recommendation/ontology.py).
        """
        graph = self._graph(); catalog = {}
        for course in graph.subjects(BASE.courseCode, None):
            code = str(graph.value(course, BASE.courseCode) or "").strip().upper()
            if not code: continue
            credits = int(float(graph.value(course, BASE.hasCredit) or graph.value(course, BASE.credit) or 0))
            if (course, RDF.type, BASE.PhysicalEducationCourse) in graph: credits = PHYSICAL_EDUCATION_REGISTRATION_CREDIT
            elif code in NON_GPA_ONE_CREDIT_COURSES: credits = NON_GPA_ONE_CREDIT_REGISTRATION_CREDIT
            elif code in ENGLISH_COURSES: credits = ENGLISH_COURSE_CREDITS
            catalog[code] = {"credits": credits, "excluded_from_accumulation": self._excluded_from_accumulation(graph, course)}
        for alias, canonical in EQUIVALENT_COURSES.items():
            if alias in catalog:
                row = catalog.pop(alias); catalog.setdefault(canonical, row)
        return catalog

    def course_detail(self, course_code: str) -> dict:
        code = str(course_code or "").strip().upper()
        # Selecting a result must be instant; the prebuilt catalog contains the
        # relationship view needed by the editor, so avoid RDF parsing here.
        if self._graph_cache is None and self.course_catalog_path.exists():
            for row in self._json(self.course_catalog_path, []):
                if row.get("code") == code and "excluded_from_accumulation" in row and "outcomes" in row:
                    return dict(row)
        graph = self._graph(); course = self._course(graph, course_code)
        def code_of(node): return str(graph.value(node, BASE.courseCode) or "").strip().upper()
        prerequisites = sorted({code_of(node) for node in graph.objects(course, BASE.hasPrerequisiteCourse) if code_of(node)})
        corequisites = sorted({code_of(node) for node in graph.objects(course, BASE.corequisiteWith) if code_of(node)})
        required_by = sorted({code_of(node) for node in graph.subjects(BASE.hasPrerequisiteCourse, course) if code_of(node)})
        # All transitive prerequisite edges, used by the UI to display the dependency chain.
        chain, visited, queue = [], {str(course)}, [course]
        while queue:
            source = queue.pop(0); source_code = code_of(source)
            for target in graph.objects(source, BASE.hasPrerequisiteCourse):
                target_code = code_of(target)
                if not target_code: continue
                chain.append({"from": source_code, "to": target_code})
                if str(target) not in visited:
                    visited.add(str(target)); queue.append(target)
        types = {str(node).split("#")[-1] for node in graph.objects(course, RDF.type)}
        course_type = next((kind for kind in self.course_form_options()["course_types"] if kind in types), "Course")
        curriculum = []
        for predicate, scope in ((BASE.isRequiredForMajor, "required_major"), (BASE.isElectiveForMajor, "elective_major"),
                                 (BASE.isRequiredForSpecialization, "required_specialization"), (BASE.isElectiveForSpecialization, "elective_specialization")):
            curriculum.extend({"scope": scope, "target": str(node).split("#")[-1]} for node in graph.objects(course, predicate))
        semester_node = graph.value(course, BASE.recommendedInSemester)
        semester_text = str(semester_node).split("#")[-1] if semester_node else ""
        return {"code": code_of(course), "name": str(graph.value(course, BASE.courseName) or "").strip(),
                "credits": float(graph.value(course, BASE.credit) or 0), "program_credits": self._program_credit(graph, course),
                "excluded_from_accumulation": self._excluded_from_accumulation(graph, course),
                "prerequisites": prerequisites, "corequisites": corequisites, "required_by": required_by, "prerequisite_chain": chain,
                "course_type": course_type, "recommended_semester": semester_text.removeprefix("Semester") or None,
                "open_semester_type": int(graph.value(course, BASE.openSemesterType) or 0) or None,
                "curriculum": curriculum,
                "name_en": str(graph.value(course, BASE.courseNameEn) or ""),
                "description": str(graph.value(course, BASE.courseDescription) or ""),
                "outcomes": self._outcomes_of(graph, course),
                "level": str(graph.value(course, BASE.trainingLevel) or ""),
                "unit": self._unit_info(graph, graph.value(course, BASE.managedByUnit)),
                "archived": str(graph.value(course, BASE.isArchived) or "false").lower() == "true"}

    # ---- Đơn vị quản lý học phần (trường / khoa / bộ môn / trung tâm) ----
    def _append_ontology_text(self, fragment: str, actor: str, action: str, payload: dict) -> dict:
        """Chèn thêm khối RDF/XML vào cuối file ontology mà không serialize lại toàn bộ (diff git nhỏ, có sao lưu)."""
        text = self.ontology_path.read_text(encoding="utf-8")
        marker = text.rfind("</rdf:RDF>")
        if marker < 0: raise ValueError("ONTOLOGY_FORMAT_UNSUPPORTED")
        updated = text[:marker] + fragment + text[marker:]
        Graph().parse(data=updated.encode("utf-8"), format="xml")  # kiểm tra hợp lệ trước khi thay file
        before, backup = self._replace_ontology(updated.encode("utf-8"))
        self._graph_cache = None
        record = {"at": datetime.now(timezone.utc).isoformat(), "actor": actor, "action": action,
                  "before_hash": before, "after_hash": self._hash(), "backup": backup, "payload": payload}
        audit = self._json(self.audit_path, []); audit.append(record); self._write_json(self.audit_path, audit)
        return record

    def ensure_units(self, actor: str = "system") -> int:
        """Thêm các đơn vị còn thiếu vào ontology (idempotent). Trả về số khối đã thêm."""
        from xml.sax.saxutils import escape
        graph = self._graph()
        ns, owl = str(BASE), str(OWL)
        blocks = []
        # File thật khai báo sẵn xmlns mặc định và rdfs ở thẻ gốc; file khác (ví dụ test) thì khai báo tại từng khối.
        header = self.ontology_path.read_text(encoding="utf-8")[:2000]
        local_ns = ("" if f'xmlns="{ns}"' in header else f' xmlns="{ns}"') + \
                   ("" if "xmlns:rdfs=" in header else ' xmlns:rdfs="http://www.w3.org/2000/01/rdf-schema#"')

        def block(local, body):
            blocks.append(f'  <rdf:Description rdf:about="{ns}{local}"{local_ns}>\n{body}  </rdf:Description>\n')

        for prop, kind in (("unitName", "DatatypeProperty"), ("unitType", "DatatypeProperty"), ("unitOrder", "DatatypeProperty"),
                           ("isPartOfUnit", "ObjectProperty"), ("courseNameEn", "DatatypeProperty"),
                           ("trainingLevel", "DatatypeProperty"), ("managedByUnit", "ObjectProperty")):
            if (BASE[prop], RDF.type, OWL[kind]) not in graph:
                block(prop, f'    <rdf:type rdf:resource="{owl}{kind}"/>\n')
        if (BASE.Unit, RDF.type, OWL.Class) not in graph:
            block("Unit", f'    <rdf:type rdf:resource="{owl}Class"/>\n'
                          f'    <rdfs:comment>{escape("Đơn vị quản lý học phần: trường, khoa, bộ môn hoặc trung tâm.")}</rdfs:comment>\n')
        for order, (uid, name, kind, parent) in enumerate(UNITS):
            if (BASE["Unit_" + uid], RDF.type, BASE.Unit) in graph: continue
            body = (f'    <rdf:type rdf:resource="{owl}NamedIndividual"/>\n    <rdf:type rdf:resource="{ns}Unit"/>\n'
                    f'    <unitName>{escape(name)}</unitName>\n    <unitType>{kind}</unitType>\n'
                    f'    <unitOrder rdf:datatype="http://www.w3.org/2001/XMLSchema#integer">{order}</unitOrder>\n')
            if parent: body += f'    <isPartOfUnit rdf:resource="{ns}Unit_{parent}"/>\n'
            block("Unit_" + uid, body)
        if blocks:
            self._append_ontology_text("".join(blocks), actor, "units_seeded", {"blocks": len(blocks), "units": len(UNITS)})
        return len(blocks)

    def _unit_rows(self) -> list[dict]:
        graph = self._graph(); rows = []
        for node in graph.subjects(RDF.type, BASE.Unit):
            parent = graph.value(node, BASE.isPartOfUnit)
            rows.append({"id": str(node).split("#")[-1].removeprefix("Unit_"), "name": str(graph.value(node, BASE.unitName) or ""),
                         "type": str(graph.value(node, BASE.unitType) or ""),
                         "parent_id": str(parent).split("#")[-1].removeprefix("Unit_") if parent else None,
                         "order": int(graph.value(node, BASE.unitOrder) or 0)})
        return sorted(rows, key=lambda row: (row["order"], row["name"]))

    def unit_options(self) -> dict:
        """Select 1 = đơn vị cấp trên; select 2 = đơn vị trực thuộc của đơn vị đã chọn."""
        rows = self._unit_rows()
        children: dict[str, list[dict]] = {}
        for row in rows:
            if row["parent_id"]: children.setdefault(row["parent_id"], []).append({"id": row["id"], "name": row["name"]})
        top = [{"id": row["id"], "name": row["name"], "type": row["type"], "has_children": row["id"] in children}
               for row in rows if not row["parent_id"]]
        return {"top": top, "children": children}

    PROGRAM_UNIT_TYPES = ("Faculty", "School")   # khoa, trường (không gồm trung tâm)

    def program_unit_options(self) -> list[dict]:
        """Đơn vị được giao quản lý CTĐT: chỉ khoa/trường cấp trên cùng (không bộ môn, không khoa trực thuộc
        trường, không trung tâm)."""
        return [{"id": row["id"], "name": row["name"], "type": row["type"]} for row in self._unit_rows()
                if not row["parent_id"] and row["type"] in self.PROGRAM_UNIT_TYPES]

    def _unit(self, graph: Graph, unit_id: str) -> URIRef:
        node = BASE["Unit_" + str(unit_id or "").strip()]
        if (node, RDF.type, BASE.Unit) not in graph: raise ValueError("UNIT_NOT_FOUND")
        if (None, BASE.isPartOfUnit, node) in graph: raise ValueError("UNIT_SUBUNIT_REQUIRED")
        return node

    def _unit_info(self, graph: Graph, node) -> dict | None:
        if node is None: return None
        name = str(graph.value(node, BASE.unitName) or "")
        parent = graph.value(node, BASE.isPartOfUnit)
        parent_name = str(graph.value(parent, BASE.unitName) or "") if parent else ""
        return {"id": str(node).split("#")[-1].removeprefix("Unit_"), "name": name, "parent_name": parent_name,
                "parent_id": str(parent).split("#")[-1].removeprefix("Unit_") if parent else None,
                "path": f"{name} - {parent_name}" if parent_name else name}

    @staticmethod
    def _check_level(level) -> str:
        level = str(level or "").strip()
        if level not in LEVELS: raise ValueError("INVALID_LEVEL")
        return level

    COURSE_NAME_SYMBOLS = " ()[]/-_+.,&"

    @classmethod
    def _course_name(cls, value, error: str) -> str:
        """Tên học phần chỉ gồm chữ, số và các ký tự trong COURSE_NAME_SYMBOLS, có ít nhất một chữ; rỗng thì trả về rỗng."""
        name = re.sub(r"\s+", " ", unicodedata.normalize("NFC", str(value or ""))).strip()
        if any(not (c.isalpha() or c.isdecimal() or c in cls.COURSE_NAME_SYMBOLS) for c in name): raise ValueError(error)
        if name and not any(c.isalpha() for c in name): raise ValueError(error)
        return name

    @staticmethod
    def _clean_text(value, limit: int, error: str) -> str:
        """Chuẩn hóa văn bản tự do (NFC, gộp khoảng trắng); từ chối ký tự điều khiển và độ dài quá giới hạn."""
        text = unicodedata.normalize("NFC", str(value or ""))
        if any(unicodedata.category(c) == "Cc" and c not in "\n\r\t" for c in text): raise ValueError(error)
        text = re.sub(r"\s+", " ", text).strip()
        if len(text) > limit: raise ValueError(error)
        return text

    def _normalize_outcomes(self, outcomes) -> list[dict]:
        """Danh sách CLO theo thứ tự nhập; nhãn a, b, c… do máy chủ gán theo vị trí (không tin nhãn từ máy khách)."""
        if not isinstance(outcomes, (list, tuple)): raise ValueError("INVALID_OUTCOMES")
        if len(outcomes) > MAX_OUTCOMES: raise ValueError("TOO_MANY_OUTCOMES")
        rows = []
        for index, item in enumerate(outcomes):
            if not isinstance(item, dict): raise ValueError("INVALID_OUTCOMES")
            text = self._clean_text(item.get("text"), MAX_OUTCOME_TEXT, "INVALID_OUTCOME_TEXT")
            level = str(item.get("level") or "").strip()
            if not text: raise ValueError("INVALID_OUTCOME_TEXT")
            if level and level not in CLO_LEVELS: raise ValueError("INVALID_OUTCOME_LEVEL")
            rows.append({"label": chr(ord("a") + index), "order": index + 1, "text": text, "level": level})
        return rows

    def _validate_course_text(self, description, outcomes):
        """Trả về (mô tả đã chuẩn hóa, CLO đã chuẩn hóa) hoặc UNSET cho phần không gửi lên."""
        if description is not UNSET: description = self._clean_text(description, MAX_COURSE_DESCRIPTION, "INVALID_DESCRIPTION")
        if outcomes is not UNSET: outcomes = self._normalize_outcomes(outcomes if outcomes is not None else [])
        return description, outcomes

    @staticmethod
    def _declare_course_text_schema(graph: Graph) -> None:
        for name, kind in COURSE_TEXT_SCHEMA: graph.add((BASE[name], RDF.type, OWL[kind]))

    @staticmethod
    def _outcomes_of(graph: Graph, course) -> list[dict]:
        rows = []
        for node in graph.objects(course, BASE.hasLearningOutcome):
            rows.append({"label": str(graph.value(node, BASE.cloLabel) or ""), "order": int(graph.value(node, BASE.cloOrder) or 0),
                         "text": str(graph.value(node, BASE.cloText) or ""), "level": str(graph.value(node, BASE.cloLevel) or "")})
        return sorted(rows, key=lambda row: (row["order"], row["label"]))

    def _apply_course_text(self, graph: Graph, course, description, outcomes) -> None:
        if description is not UNSET:
            graph.remove((course, BASE.courseDescription, None))
            if description: graph.add((course, BASE.courseDescription, Literal(description)))
        if outcomes is not UNSET:
            code = str(graph.value(course, BASE.courseCode)).strip().upper()
            for node in list(graph.objects(course, BASE.hasLearningOutcome)): graph.remove((node, None, None))
            graph.remove((course, BASE.hasLearningOutcome, None))
            for row in outcomes:
                node = BASE[f"CLO_{code}_{row['label']}"]
                graph.add((node, RDF.type, OWL.NamedIndividual)); graph.add((node, RDF.type, BASE.CourseLearningOutcome))
                graph.add((node, BASE.cloLabel, Literal(row["label"])))
                graph.add((node, BASE.cloOrder, Literal(row["order"])))
                graph.add((node, BASE.cloText, Literal(row["text"])))
                if row["level"]: graph.add((node, BASE.cloLevel, Literal(row["level"])))
                graph.add((course, BASE.hasLearningOutcome, node))
        if description is not UNSET or outcomes is not UNSET: self._declare_course_text_schema(graph)

    def ensure_course_text_schema(self, actor: str = "system") -> int:
        """Khai báo thuộc tính mô tả học phần và CLO trong ontology (idempotent, chèn khối nhỏ, không serialize lại cả file).
        Trả về số khai báo đã thêm. Script import đề cương nên gọi hàm này một lần trước khi ghi dữ liệu."""
        from xml.sax.saxutils import escape
        graph = self._graph(); ns, owl = str(BASE), str(OWL)
        header = self.ontology_path.read_text(encoding="utf-8")[:2000]
        local_ns = ("" if f'xmlns="{ns}"' in header else f' xmlns="{ns}"') + \
                   ("" if "xmlns:rdfs=" in header else ' xmlns:rdfs="http://www.w3.org/2000/01/rdf-schema#"')
        blocks = []
        for name, kind in COURSE_TEXT_SCHEMA:
            if (BASE[name], RDF.type, OWL[kind]) in graph: continue
            body = f'    <rdf:type rdf:resource="{owl}{kind}"/>\n'
            if name == "CourseLearningOutcome":
                body += f'    <rdfs:comment>{escape("Chuẩn đầu ra của học phần (CLO) trong đề cương chi tiết.")}</rdfs:comment>\n'
            blocks.append(f'  <rdf:Description rdf:about="{ns}{name}"{local_ns}>\n{body}  </rdf:Description>\n')
        if blocks:
            self._append_ontology_text("".join(blocks), actor, "course_text_schema_ensured", {"declared": len(blocks)})
        return len(blocks)

    def import_course_texts(self, actor: str, rows: list[dict]) -> dict:
        """Thêm hàng loạt mô tả/CLO cho học phần CHƯA có nội dung đó, trong MỘT lần lưu (tất cả hoặc không gì cả).

        Mỗi dòng: {"code", "description" (bỏ qua nếu không có khóa này), "outcomes": [{"text", "level"?}] (bỏ qua nếu không có khóa)}.
        Chỉ chèn thêm khối RDF/XML vào cuối file (diff git nhỏ, không serialize lại cả file 20 MB); vì vậy không ghi đè được
        nội dung đã có: học phần đã có mô tả/CLO cho trường được gửi thì báo lỗi COURSE_TEXT_ALREADY_SET, dùng update_course để sửa.
        Không đụng tên, tín chỉ, tiên quyết, song hành."""
        from xml.sax.saxutils import escape, quoteattr
        graph = self._graph(); ns = str(BASE)
        header = self.ontology_path.read_text(encoding="utf-8")[:2000]
        local_ns = ("" if f'xmlns="{ns}"' in header else f' xmlns="{ns}"') + \
                   ("" if "xmlns:rdfs=" in header else ' xmlns:rdfs="http://www.w3.org/2000/01/rdf-schema#"')
        blocks, codes, seen = [], [], set()
        for row in rows:
            course = self._course(graph, row["code"]); code = str(row["code"]).strip().upper()
            if code in seen: raise ValueError(f"DUPLICATE_COURSE_IN_IMPORT:{code}")
            seen.add(code)
            description, outcomes = self._validate_course_text(row["description"] if "description" in row else UNSET,
                                                               row["outcomes"] if "outcomes" in row else UNSET)
            if (description not in (UNSET, "") and graph.value(course, BASE.courseDescription) is not None) or \
               (outcomes not in (UNSET, []) and next(graph.objects(course, BASE.hasLearningOutcome), None) is not None):
                raise ValueError(f"COURSE_TEXT_ALREADY_SET:{code}")
            props, nodes = "", ""
            if description not in (UNSET, ""): props += f"    <courseDescription>{escape(description)}</courseDescription>\n"
            for item in [] if outcomes in (UNSET, None) else outcomes:
                node = f"{ns}CLO_{code}_{item['label']}"
                props += f"    <hasLearningOutcome rdf:resource={quoteattr(node)}/>\n"
                nodes += (f"  <rdf:Description rdf:about={quoteattr(node)}{local_ns}>\n"
                          f'    <rdf:type rdf:resource="{OWL}NamedIndividual"/>\n    <rdf:type rdf:resource="{ns}CourseLearningOutcome"/>\n'
                          f"    <cloLabel>{item['label']}</cloLabel>\n"
                          f'    <cloOrder rdf:datatype="http://www.w3.org/2001/XMLSchema#integer">{item["order"]}</cloOrder>\n'
                          f"    <cloText>{escape(item['text'])}</cloText>\n"
                          + (f"    <cloLevel>{escape(item['level'])}</cloLevel>\n" if item["level"] else "") + "  </rdf:Description>\n")
            if props:
                blocks.append(f"  <rdf:Description rdf:about={quoteattr(str(course))}{local_ns}>\n{props}  </rdf:Description>\n{nodes}")
                codes.append(code)
        if not codes: return {"updated": 0, "codes": []}
        self._append_ontology_text("".join(blocks), actor, "course_texts_imported", {"count": len(codes), "course_codes": codes})
        self._graph()   # nạp lại từ file mới: course_detail không được đọc dòng cũ trong chỉ mục
        catalog = {row.get("code"): row for row in self._json(self.course_catalog_path, [])}
        for code in codes: catalog[code] = self.course_detail(code)
        self._course_cache = sorted(catalog.values(), key=lambda item: item["code"])
        self._write_json(self.course_catalog_path, self._course_cache)
        return {"updated": len(codes), "codes": codes}

    def _validate_course_meta(self, graph: Graph, name_en, level, unit_id, excluded=UNSET) -> None:
        """Kiểm tra trước khi sửa graph để lỗi không để lại dữ liệu dở dang trong bộ nhớ đệm."""
        if excluded is not UNSET and not isinstance(excluded, bool): raise ValueError("INVALID_COURSE_DATA")
        if name_en is not UNSET and len(str(name_en or "").strip()) > 200: raise ValueError("INVALID_COURSE_DATA")
        if level is not UNSET and level not in (None, ""): self._check_level(level)
        if unit_id is not UNSET and unit_id not in (None, ""): self._unit(graph, unit_id)

    def _apply_course_meta(self, graph: Graph, course, name_en, level, unit_id, excluded=UNSET) -> None:
        if excluded is not UNSET:
            graph.add((BASE.excludedFromAccumulation, RDF.type, OWL.DatatypeProperty))
            graph.set((course, BASE.excludedFromAccumulation, Literal(excluded)))
        if name_en is not UNSET:
            name_en = str(name_en or "").strip()
            if len(name_en) > 200: raise ValueError("INVALID_COURSE_DATA")
            graph.remove((course, BASE.courseNameEn, None))
            if name_en: graph.add((course, BASE.courseNameEn, Literal(name_en)))
        if level is not UNSET:
            graph.remove((course, BASE.trainingLevel, None))
            if level not in (None, ""): graph.add((course, BASE.trainingLevel, Literal(self._check_level(level))))
        if unit_id is not UNSET:
            graph.remove((course, BASE.managedByUnit, None))
            if unit_id not in (None, ""): graph.add((course, BASE.managedByUnit, self._unit(graph, unit_id)))

    def course_form_options(self) -> dict:
        """Ontology-backed choices required to create a complete Course individual."""
        graph = self._graph()
        def codes(kind):
            return sorted(str(node).split("#")[-1] for node in graph.subjects(RDF.type, kind))
        return {
            "course_types": ["CoreCourse", "ElectiveCourse", "FoundationCourse", "GeneralEducationCourse", "GraduationCourse", "PhysicalEducationCourse"],
            "majors": codes(BASE.Major), "specializations": codes(BASE.Specialization),
            "semesters": [int(str(node).split("#")[-1].removeprefix("Semester")) for node in graph.subjects(RDF.type, BASE.Semester)],
            "open_semester_types": [1, 2, 12],
            "levels": list(LEVELS), "clo_levels": list(CLO_LEVELS), "units": self.unit_options(),
        }

    def create_course(self, actor: str, course_code: str, name: str, credits, name_en=None, level=None,
                      unit_id=None, prerequisites=(), corequisites=(), excluded_from_accumulation=UNSET,
                      description=UNSET, outcomes=UNSET) -> dict:
        """Create the shared course catalog entry; CTĐT owns its semester placement."""
        course_code = str(course_code or "").strip().upper()
        name = self._course_name(name, "INVALID_COURSE_NAME")
        if name_en is not None: name_en = self._course_name(name_en, "INVALID_COURSE_NAME_EN")
        if not re.fullmatch(r"[A-Z0-9][A-Z0-9_-]{1,63}", course_code):
            raise ValueError("INVALID_COURSE_CODE")
        try:
            credits = float(credits)
        except (TypeError, ValueError):
            raise ValueError("INVALID_CREDITS")
        if credits != int(credits):
            raise ValueError("INVALID_CREDITS")
        if not name or credits < 0 or credits > 10:
            raise ValueError("INVALID_COURSE_DATA")

        graph = self._graph()
        if list(graph.subjects(BASE.courseCode, Literal(course_code))):
            raise ValueError("COURSE_ALREADY_EXISTS")

        def resolve(values):
            nodes = []
            for value in values or []:
                node = self._course(graph, value)
                if node not in nodes: nodes.append(node)
            return nodes
        prereq_nodes, coreq_nodes = resolve(prerequisites), resolve(corequisites)
        if set(prereq_nodes) & set(coreq_nodes): raise ValueError("RELATION_CONFLICT")
        meta = (name_en if name_en is not None else UNSET, level if level is not None else UNSET,
                unit_id if unit_id is not None else UNSET, excluded_from_accumulation)
        self._validate_course_meta(graph, *meta)
        description, outcomes = self._validate_course_text(description, outcomes)

        course = BASE[course_code]
        graph.add((course, RDF.type, BASE.Course))
        graph.add((course, RDF.type, OWL.NamedIndividual))
        graph.add((course, BASE.courseCode, Literal(course_code)))
        graph.add((course, BASE.courseName, Literal(name)))
        graph.add((course, BASE.credit, Literal(credits)))
        self._apply_course_meta(graph, course, *meta)
        self._apply_course_text(graph, course, description, outcomes)
        for node in prereq_nodes: graph.add((course, BASE.hasPrerequisiteCourse, node))
        for node in coreq_nodes:
            graph.add((course, BASE.corequisiteWith, node)); graph.add((node, BASE.corequisiteWith, course))
        self._publish(graph, actor, "course_created", {
            "has_description": bool(description) and description is not UNSET,
            "outcome_count": len(outcomes) if outcomes is not UNSET else 0,
            "course_code": course_code, "name": name, "name_en": str(name_en or ""), "credits": credits,
            "level": level, "unit_id": unit_id,
            "excluded_from_accumulation": self._excluded_from_accumulation(graph, course),
            "prerequisites": [str(graph.value(n, BASE.courseCode)) for n in prereq_nodes],
            "corequisites": [str(graph.value(n, BASE.courseCode)) for n in coreq_nodes],
        })

        detail = self.course_detail(course_code)
        catalog = [row for row in self._json(self.course_catalog_path, []) if row.get("code") != course_code]
        # Quan hệ song hành đối xứng làm thay đổi các học phần liên quan: làm mới các dòng đó.
        touched = {str(graph.value(n, BASE.courseCode)).upper() for n in coreq_nodes}
        catalog = [self.course_detail(row["code"]) if row.get("code") in touched else row for row in catalog]
        catalog.append(detail)
        self._course_cache = sorted(catalog, key=lambda item: item["code"])
        self._write_json(self.course_catalog_path, self._course_cache)
        return detail

    def update_course(self, actor: str, course_code: str, name: str, credits, prerequisites, corequisites,
                      name_en=UNSET, level=UNSET, unit_id=UNSET, excluded_from_accumulation=UNSET,
                      description=UNSET, outcomes=UNSET) -> dict:
        graph = self._graph(); course = self._course(graph, course_code)
        name = self._course_name(name, "INVALID_COURSE_NAME")
        if name_en is not UNSET: name_en = self._course_name(name_en, "INVALID_COURSE_NAME_EN")
        try: credits = float(credits)
        except (TypeError, ValueError): raise ValueError("INVALID_CREDITS")
        if credits != int(credits): raise ValueError("INVALID_CREDITS")
        if not name or credits < 0 or credits > 10: raise ValueError("INVALID_COURSE_DATA")
        def resolve_many(values):
            nodes = []
            for value in values or []:
                node = self._course(graph, value)
                if node == course: raise ValueError("SELF_RELATION_NOT_ALLOWED")
                if node not in nodes: nodes.append(node)
            return nodes
        prereq_nodes, coreq_nodes = resolve_many(prerequisites), resolve_many(corequisites)
        # Avoid adding any prerequisite edge that closes a cycle.
        def reaches(start, wanted):
            seen, queue = set(), [start]
            while queue:
                node = queue.pop()
                if node == wanted: return True
                if node in seen: continue
                seen.add(node); queue.extend(graph.objects(node, BASE.hasPrerequisiteCourse))
            return False
        if any(reaches(node, course) for node in prereq_nodes): raise ValueError("PREREQUISITE_CYCLE_NOT_ALLOWED")
        self._validate_course_meta(graph, name_en, level, unit_id, excluded_from_accumulation)
        description, outcomes = self._validate_course_text(description, outcomes)
        graph.set((course, BASE.courseName, Literal(name)))
        graph.set((course, BASE.credit, Literal(credits)))
        self._apply_course_meta(graph, course, name_en, level, unit_id, excluded_from_accumulation)
        self._apply_course_text(graph, course, description, outcomes)
        graph.remove((course, BASE.hasPrerequisiteCourse, None))
        for node in prereq_nodes: graph.add((course, BASE.hasPrerequisiteCourse, node))
        # Keep corequisite links symmetric while replacing the selected course's links.
        old_coreqs = list(graph.objects(course, BASE.corequisiteWith))
        graph.remove((course, BASE.corequisiteWith, None))
        for node in old_coreqs: graph.remove((node, BASE.corequisiteWith, course))
        for node in coreq_nodes:
            graph.add((course, BASE.corequisiteWith, node)); graph.add((node, BASE.corequisiteWith, course))
        self._publish(graph, actor, "course_updated", {"course_code": course_code.upper(), "name": name,
                      "description_changed": description is not UNSET, "outcome_count": None if outcomes is UNSET else len(outcomes),
                      "credits": credits, "excluded_from_accumulation": self._excluded_from_accumulation(graph, course),
                      "prerequisites": [code_of for code_of in (str(graph.value(n, BASE.courseCode)) for n in prereq_nodes)],
                      "corequisites": [code_of for code_of in (str(graph.value(n, BASE.courseCode)) for n in coreq_nodes)]})
        # Refresh the one changed entry in the lightweight search index.
        detail = self.course_detail(course_code)
        catalog = self._json(self.course_catalog_path, [])
        replacement = detail
        catalog = [replacement if row.get("code") == course_code.upper() else row for row in catalog]
        if not any(row.get("code") == course_code.upper() for row in catalog): catalog.append(replacement)
        self._course_cache = sorted(catalog, key=lambda item: item["code"])
        self._write_json(self.course_catalog_path, self._course_cache)
        return detail

    def _set_course_archived(self, actor: str, course_code: str, archived: bool) -> dict:
        graph = self._graph(); course = self._course(graph, course_code)
        code = str(graph.value(course, BASE.courseCode)).strip().upper()
        if archived:
            dependents = {str(graph.value(node, BASE.courseCode)).strip().upper()
                          for node in graph.subjects(BASE.hasPrerequisiteCourse, course)
                          if str(graph.value(node, BASE.isArchived) or "false").lower() != "true"}
            # Tiên quyết riêng của CTĐT cũng là một phụ thuộc.
            dependents |= {str(graph.value(graph.value(rule, BASE.ofCourse), BASE.courseCode) or "").strip().upper()
                           for rule in graph.subjects(BASE.programPrerequisite, course)} - {""}
            dependents = sorted(dependents)
            if dependents:
                raise ValueError("COURSE_IN_USE:" + ",".join(dependents))
        graph.set((course, BASE.isArchived, Literal(archived)))
        self._publish(graph, actor, "course_archived" if archived else "course_restored", {"course_code": code})
        detail = self.course_detail(code)
        catalog = [detail if row.get("code") == code else row for row in self._json(self.course_catalog_path, [])]
        if not any(row.get("code") == code for row in catalog): catalog.append(detail)
        self._course_cache = sorted(catalog, key=lambda item: item["code"])
        self._write_json(self.course_catalog_path, self._course_cache)
        return detail

    def course_references(self, graph: Graph, course) -> dict[str, list[str]]:
        """Những gì trong ontology còn trỏ tới học phần (chặn xóa hẳn)."""
        code_of = lambda n: str(graph.value(n, BASE.courseCode) or "").strip().upper()
        local = lambda n: str(n).split("#")[-1]

        def program_of(node):
            for program in graph.subjects(BASE.hasCurriculumSection, node): return self._program_code(graph, program)
            for program in graph.subjects(BASE.hasProgramCourse, node): return self._program_code(graph, program)
            for curriculum in graph.subjects(BASE.hasSemester, node):
                for program in graph.subjects(BASE.hasCurriculum, curriculum): return self._program_code(graph, program)
                return local(curriculum)
            return local(node)

        refs: dict[str, set] = {}
        add = lambda kind, value: refs.setdefault(kind, set()).add(value)
        for subject, predicate in graph.subject_predicates(course):
            name = local(predicate)
            if name == "hasPrerequisiteCourse": add("prerequisite", code_of(subject) or local(subject))
            elif name == "corequisiteWith": add("corequisite", code_of(subject) or local(subject))
            elif name in ("hasRequiredCourse", "hasElectiveCourse", "hasCourse"): add("curriculum", program_of(subject))
            elif name in ("ofCourse", "programPrerequisite", "programCorequisite"): add("program_rule", program_of(subject))
            elif name in ("attemptForCourse", "forCourse"): add("history", local(subject))
            else: add("other", f"{local(subject)} {name}")
        for related in graph.objects(course, BASE.corequisiteWith):   # song hành đối xứng
            add("corequisite", code_of(related) or local(related))
        result = {k: sorted(v) for k, v in refs.items()}
        if "history" in result: result["history"] = [str(len(result["history"]))]   # chỉ cần số lượt học
        return result

    def delete_course(self, actor: str, course_code: str) -> dict:
        """Xóa hẳn học phần khỏi ontology. Chỉ khi không còn quan hệ, khung CTĐT, quy định riêng của CTĐT
        hay lịch sử học nào trỏ tới; ngược lại báo COURSE_REFERENCED (dùng Lưu trữ thay vì xóa)."""
        graph = self._graph(); course = self._course(graph, course_code)
        code = str(graph.value(course, BASE.courseCode)).strip().upper()
        refs = self.course_references(graph, course)
        if refs:
            raise ValueError("COURSE_REFERENCED:" + "|".join(f"{k}={','.join(v)}" for k, v in sorted(refs.items())))
        name = str(graph.value(course, BASE.courseName) or "")
        graph.remove((course, None, None))
        record = self._publish(graph, actor, "course_deleted", {"course_code": code, "name": name})
        catalog = [row for row in self._json(self.course_catalog_path, []) if row.get("code") != code]
        self._course_cache = catalog
        self._write_json(self.course_catalog_path, self._course_cache)
        return {**record, "course_code": code}

    def archive_course(self, actor: str, course_code: str) -> dict:
        return self._set_course_archived(actor, course_code, True)

    def restore_course(self, actor: str, course_code: str) -> dict:
        return self._set_course_archived(actor, course_code, False)

    def set_relation(self, actor: str, relation: str, course_code: str, related_course_code: str, enabled: bool) -> dict:
        if relation not in {"prerequisite", "corequisite"}: raise ValueError("INVALID_RELATION")
        graph = self._graph(); course, related = self._course(graph, course_code), self._course(graph, related_course_code)
        if course == related: raise ValueError("SELF_RELATION_NOT_ALLOWED")
        predicate = BASE.hasPrerequisiteCourse if relation == "prerequisite" else BASE.corequisiteWith
        if enabled: graph.add((course, predicate, related))
        else: graph.remove((course, predicate, related))
        # Corequisites are symmetric by contract.
        if relation == "corequisite":
            if enabled: graph.add((related, predicate, course))
            else: graph.remove((related, predicate, course))
        return self._publish(graph, actor, f"{relation}_{'added' if enabled else 'removed'}", {
            "course_code": course_code.upper(), "related_course_code": related_course_code.upper()})

    COURSE_TYPE_ORDER = ["CoreCourse", "FoundationCourse", "GeneralEducationCourse", "ElectiveCourse",
                         "GraduationCourse", "PhysicalEducationCourse"]
    COURSE_TYPE_LABELS = {
        "FoundationCourse": "Cơ sở ngành",
        "CoreCourse": "Chuyên ngành bắt buộc",
        "ElectiveCourse": "Chuyên ngành tự chọn",
        "GeneralEducationCourse": "Đại cương",
        "GraduationCourse": "Tốt nghiệp",
        "PhysicalEducationCourse": "Giáo dục thể chất",
    }

    @staticmethod
    def _is_student_node(graph, node) -> bool:
        """Sinh viên cũng có followsTrainingProgram; nhận diện bằng rdf:type chứ không theo tiền tố IRI (vd. SV0010)."""
        return ((node, RDF.type, BASE.Student) in graph or (node, RDF.type, BASE.RegularStudent) in graph
                or str(node).split("#")[-1].startswith("SV_"))

    def list_programs(self) -> list[dict]:
        graph = self._graph(); rows = []
        catalog = None  # chỉ cần cho CTĐT cũ chưa có khung riêng
        for subject in graph.subjects(RDF.type, BASE.TrainingProgram):
            prog_id = self._program_code(graph, subject)
            followers = list(graph.subjects(BASE.followsTrainingProgram, subject))
            students_count = sum(1 for s in followers if self._is_student_node(graph, s))
            classes_count = len({str(graph.value(s, BASE.classCode) or graph.value(s, RDFS.label)
                                     or str(s).split("#")[-1].replace("Class_", "").replace("_", "."))
                                 for s in followers if not self._is_student_node(graph, s)})
            own = self._own_curriculum_rows(graph, subject)
            if own is not None:
                course_count = len(own)
                total_credits = float(graph.value(subject, BASE.totalCredits) or 0)
                semesters_count = max([8] + [row["semester"] for row in own])
            else:
                catalog = catalog if catalog is not None else self.list_courses()
                course_count = len(catalog)
                total_credits = sum(float(c.get("credits", 0)) for c in catalog)
                semesters_count = 8
            rows.append({
                "program_id": prog_id,
                "name": str(graph.value(subject, BASE.programName) or ""),
                "major_name": str(graph.value(graph.value(subject, BASE.forMajor), BASE.majorName) or "") if (subject, BASE.forMajor, None) in graph else "",
                "major_code": str(graph.value(subject, BASE.majorCode) or ""),
                "archived": str(graph.value(subject, BASE.isArchived) or "false").lower() == "true",
                "course_count": course_count,
                "total_credits": total_credits,
                "semesters_count": semesters_count,
                "classes_count": classes_count,
                "students_count": students_count
            })
        return sorted(rows, key=lambda item: item["program_id"])

    def _program_course_item(self, graph: Graph, c, semester: int, kind: str | None, section: dict | None = None,
                             rule: dict | None = None) -> dict:
        types = [str(t).split("#")[-1] for t in graph.objects(c, RDF.type)]
        c_type = next((t for t in self.COURSE_TYPE_ORDER if t in types), "Course")
        if kind is None: kind = "elective" if c_type == "ElectiveCourse" else "required"
        return {
            "code": str(graph.value(c, BASE.courseCode) or "").strip().upper(),
            "name": str(graph.value(c, BASE.courseName) or "").strip(),
            "credits": self._program_credit(graph, c),
            "catalog_credits": float(graph.value(c, BASE.credit) or 0),
            "type": c_type,
            "type_label": self.COURSE_TYPE_LABELS.get(c_type, "Học phần"),
            "kind": kind,
            "block": section["block"] if section else None,
            "specialization": section["specialization"] if section else None,
            "section_id": section["section_id"] if section else None,
            "open_semester_type": int(graph.value(c, BASE.openSemesterType) or 0) or None,
            **self._relation_fields(graph, c, rule or {}),
            "semester": semester,
        }

    def _relation_fields(self, graph: Graph, course, rule: dict) -> dict:
        """prerequisites/corequisites là quan hệ ÁP DỤNG trong CTĐT; catalog_* là quan hệ chung của học phần."""
        fields = {}
        for relation in ("prerequisite", "corequisite"):
            catalog = self._catalog_relation(graph, course, relation)
            mode = rule.get(f"{relation}_mode", "catalog")
            fields[f"{relation}_mode"] = mode
            fields[f"catalog_{relation}s"] = catalog
            fields[f"{relation}s"] = catalog if mode == "catalog" else list(rule.get(f"{relation}s", []))
        return fields

    def specialization_options(self, allowed: set[str] | None = None) -> list[dict]:
        """Chuyên ngành trong ontology; có `allowed` thì chỉ các chuyên ngành đó (chuyên ngành của CTĐT)."""
        graph = self._graph(); rows = []
        for node in graph.subjects(RDF.type, BASE.Specialization):
            majors = [str(m).split("#")[-1] for m in graph.subjects(BASE.hasSpecialization, node)]
            if allowed is not None and str(node).split("#")[-1] not in allowed: continue
            rows.append({"id": str(node).split("#")[-1], "name": str(graph.value(node, BASE.specializationName) or ""),
                         "majors": sorted(majors)})
        return sorted(rows, key=lambda r: (r["majors"], r["name"]))

    def program_detail(self, program_id: str) -> dict:
        graph = self._graph()
        node = self._program(graph, program_id)
        name = str(graph.value(node, BASE.programName) or "")
        archived = str(graph.value(node, BASE.isArchived) or "false").lower() == "true"
        prog_code = self._program_code(graph, node)

        followers = list(graph.subjects(BASE.followsTrainingProgram, node))
        class_nodes = [s for s in followers if not self._is_student_node(graph, s)]
        students_count = len(followers) - len(class_nodes)
        # Một lớp có thể có hai node (Class_<mã> và node cũ nhập tay): gộp theo mã lớp để không hiện trùng.
        by_name = {}
        for n in class_nodes:
            label = str(graph.value(n, BASE.classCode) or graph.value(n, RDFS.label)
                        or str(n).split("#")[-1].replace("Class_", "").replace("_", "."))
            by_name.setdefault(label, {"code": str(n).split("#")[-1], "name": label})
        classes = sorted(by_name.values(), key=lambda c: c["name"])

        own = self._own_curriculum_rows(graph, node)
        sections = self._own_sections(graph, node) if own is not None else []
        section_by_id = {s["section_id"]: s for s in sections}
        if own is not None:
            rules = self._program_course_rules(graph, node)
            items = [self._program_course_item(graph, r["node"], r["semester"], r["kind"], section_by_id.get(r.get("section_id")),
                                               rules.get(str(graph.value(r["node"], BASE.courseCode) or "").strip().upper()))
                     for r in own]
            semester_numbers = range(1, max([8] + [r["semester"] for r in own]) + 1)
        else:
            # CTĐT cũ chưa có khung riêng: dùng học kỳ khuyến nghị chung của học phần.
            items = [self._program_course_item(graph, c, i, None)
                     for i in range(1, 9) for c in graph.subjects(BASE.recommendedInSemester, BASE[f"Semester{i}"])]
            semester_numbers = range(1, 9)

        def counted(x):  # học phần tính vào tổng: không thuộc I.4, không thuộc phần riêng của chuyên ngành
            return x["block"] not in self.NON_CREDIT_BLOCKS and not x["specialization"]

        credit_by_type, semesters = {}, []
        for item in items:
            credit_by_type[item["type"]] = credit_by_type.get(item["type"], 0.0) + item["credits"]
        for sem_i in semester_numbers:
            sem_courses = sorted((x for x in items if x["semester"] == sem_i), key=lambda x: (x["block"] or "", x["code"]))
            required = sum(x["credits"] for x in sem_courses if x["kind"] == "required" and counted(x))
            options = sum(x["credits"] for x in sem_courses if x["kind"] == "elective" and counted(x))
            semesters.append({
                "semester": sem_i,
                "title": f"Học kỳ {sem_i}",
                "course_count": len(sem_courses),
                "total_credits": required + options,
                "required_credits": required,
                "elective_option_credits": options,
                "courses": sem_courses
            })

        if own is not None:
            totals = self._program_totals(sections)
        else:  # dữ liệu cũ không có khối kiến thức: giữ cách tính cũ
            required_total = sum(s["required_credits"] for s in semesters)
            elective_total = sum(s["elective_option_credits"] for s in semesters)
            totals = {"total_credits": required_total + elective_total, "required_credits": required_total,
                      "elective_credits": elective_total, "totals_by_specialization": {}}
        type_total = sum(credit_by_type.values())
        formatted_type_distribution = [
            {"type": k, "label": self.COURSE_TYPE_LABELS.get(k, k), "credits": v,
             "percentage": round((v / type_total) * 100, 1) if type_total > 0 else 0}
            for k, v in sorted(credit_by_type.items(), key=lambda x: x[1], reverse=True) if v > 0
        ]

        return {
            "program_id": prog_code,
            "name": name,
            "archived": archived,
            "has_own_curriculum": own is not None,
            "info": self._program_info(graph, node),
            "total_courses": len(items),
            **totals,
            "knowledge_blocks": self._block_tree(sections),
            "sections": sections,
            "specialization_options": self.specialization_options(self._allowed_specializations(graph, node)),
            "block_options": [{"block": b, "name": n, "part": p} for b, n, p in self.KNOWLEDGE_BLOCKS],
            "semesters_count": len(semesters),
            "semesters": semesters,
            "classes_count": len(classes),
            "students_count": students_count,
            "classes": classes,
            "credit_by_type": formatted_type_distribution
        }

    # ---- Khung CTĐT riêng theo khối kiến thức ----
    # I. Giáo dục tổng quát (I.1–I.4) và II. Giáo dục chuyên nghiệp (II.1–II.3). Mỗi khối gồm phần bắt buộc
    # và (có thể) một nhóm tự chọn "tích lũy đủ X"; riêng II.2 có phần chung của ngành và phần riêng của
    # từng chuyên ngành. Bắt buộc/tự chọn là thuộc tính của (CTĐT, học phần): cùng một học phần có thể bắt buộc ở
    # CTĐT này và tự chọn ở CTĐT khác.
    MAX_PROGRAM_SEMESTERS = 12
    COURSE_KINDS = ("required", "elective")
    PARTS = {"I": "Giáo dục tổng quát", "II": "Giáo dục chuyên nghiệp"}
    KNOWLEDGE_BLOCKS = (
        ("I.1", "Xã hội, Nhân văn và Nghệ thuật", "I"),
        ("I.2", "Toán, Tin học, Tự nhiên, Công nghệ và Môi trường", "I"),
        ("I.3", "Ngoại ngữ", "I"),
        ("I.4", "Thể chất và Quốc phòng – An ninh", "I"),
        ("II.1", "Cơ sở ngành", "II"),
        ("II.2", "Ngành", "II"),
        ("II.3", "Tốt nghiệp", "II"),
    )
    BLOCK_NAMES = {b: n for b, n, _ in KNOWLEDGE_BLOCKS}
    SPECIALIZATION_BLOCK = "II.2"
    NON_CREDIT_BLOCKS = frozenset({"I.4"})        # chứng chỉ riêng: không cộng vào tổng tín chỉ CTĐT
    UNITS = ("credits", "courses")

    @classmethod
    def _default_unit(cls, block: str) -> str:
        return "courses" if block in cls.NON_CREDIT_BLOCKS else "credits"

    @staticmethod
    def _section_id(block: str, specialization: str | None) -> str:
        return block.replace(".", "_") + (f"_{specialization}" if specialization else "")

    def _section_label(self, block: str, specialization_name: str | None) -> str:
        return f"{block} {self.BLOCK_NAMES[block]}" + (f" – CN {specialization_name}" if specialization_name else "")

    @staticmethod
    def _num(value: float) -> Literal:
        return Literal(int(value)) if float(value).is_integer() else Literal(float(value))

    @staticmethod
    def _program_code(graph: Graph, node) -> str:
        return str(graph.value(node, BASE.programCode) or node).split("#")[-1]

    def _ensure_curriculum_vocabulary(self, graph: Graph) -> None:
        """Khai báo (idempotent) lớp/thuộc tính dùng cho khung CTĐT riêng."""
        def declare(local, kind, label, **extra):
            node = BASE[local]
            graph.add((node, RDF.type, kind)); graph.add((node, RDFS.label, Literal(label, lang="vi")))
            for predicate, value in extra.items(): graph.add((node, getattr(RDFS, predicate), value))
        declare("ProgramSemester", OWL.Class, "Học kỳ trong khung CTĐT", subClassOf=BASE.Semester)
        declare("CurriculumSection", OWL.Class, "Phần của khối kiến thức trong CTĐT (chung hoặc theo chuyên ngành)")
        declare("hasRequiredCourse", OWL.ObjectProperty, "có học phần bắt buộc", subPropertyOf=BASE.hasCourse)
        declare("hasElectiveCourse", OWL.ObjectProperty, "có học phần tự chọn", subPropertyOf=BASE.hasCourse)
        declare("hasCurriculumSection", OWL.ObjectProperty, "có phần khối kiến thức")
        declare("forSpecialization", OWL.ObjectProperty, "dành cho chuyên ngành")
        declare("knowledgeBlock", OWL.DatatypeProperty, "mã khối kiến thức (I.1…II.3)")
        declare("knowledgeBlockName", OWL.DatatypeProperty, "tên khối kiến thức")
        declare("knowledgePart", OWL.DatatypeProperty, "phần (I: giáo dục tổng quát, II: giáo dục chuyên nghiệp)")
        declare("electiveRequirement", OWL.DatatypeProperty, "số lượng tự chọn phải tích lũy (X)")
        declare("electiveRequirementUnit", OWL.DatatypeProperty, "đơn vị của X: credits hoặc courses")
        declare("programCredit", OWL.DatatypeProperty,
                "tín chỉ của học phần trong khung CTĐT khi credit=0 (GDTC, GDQP-AN, Nhập môn ngành); không dùng cho GPA/tích lũy")
        declare("countsTowardTotal", OWL.DatatypeProperty, "có tính vào tổng tín chỉ CTĐT")
        declare("startSemester", OWL.DatatypeProperty, "học kỳ sớm nhất của nhóm tự chọn")
        declare("totalCredits", OWL.DatatypeProperty, "tổng số tín chỉ")
        declare("requiredCredits", OWL.DatatypeProperty, "số tín chỉ bắt buộc")
        declare("electiveCredits", OWL.DatatypeProperty, "số tín chỉ tự chọn phải tích lũy")
        declare("electiveOptionCredits", OWL.DatatypeProperty, "tổng tín chỉ các học phần tự chọn được đưa ra")
        declare("electiveOptionCount", OWL.DatatypeProperty, "số học phần tự chọn được đưa ra")
        declare("courseCount", OWL.DatatypeProperty, "số học phần")
        # Tiên quyết / song hành theo CTĐT: ghi đè quan hệ chung của học phần cho riêng một CTĐT.
        declare("ProgramCourse", OWL.Class, "Quy định riêng của một học phần trong một CTĐT")
        declare("hasProgramCourse", OWL.ObjectProperty, "có quy định học phần riêng")
        declare("ofCourse", OWL.ObjectProperty, "áp dụng cho học phần")
        declare("prerequisiteMode", OWL.DatatypeProperty, "cách xác định tiên quyết trong CTĐT: none | custom")
        declare("programPrerequisite", OWL.ObjectProperty, "học phần tiên quyết (riêng của CTĐT)")
        declare("corequisiteMode", OWL.DatatypeProperty, "cách xác định song hành trong CTĐT: none | custom")
        declare("programCorequisite", OWL.ObjectProperty, "học phần song hành (riêng của CTĐT)")

    def _allowed_specializations(self, graph: Graph, program) -> set[str] | None:
        """Chuyên ngành được dùng trong khung: các chuyên ngành chọn cho CTĐT (hasProgramSpecialization).
        CTĐT cũ chưa gắn ngành và chưa chọn chuyên ngành: None (không giới hạn)."""
        if program is None: return None
        chosen = {str(s).split("#")[-1] for s in graph.objects(program, BASE.hasProgramSpecialization)}
        if chosen or graph.value(program, BASE.forMajor) is not None: return chosen
        return None

    def _specialization(self, graph: Graph, value, allowed: set[str] | None = None) -> str | None:
        spec = str(value or "").strip()
        if not spec: return None
        if (BASE[spec], RDF.type, BASE.Specialization) not in graph: raise ValueError(f"SPECIALIZATION_NOT_FOUND:{spec}")
        if allowed is not None and spec not in allowed: raise ValueError(f"SPECIALIZATION_NOT_IN_PROGRAM:{spec}")
        return spec

    # ---- Thông tin chung về chương trình (mục I của văn bản CTĐT) ----
    PROGRAM_LEVELS = LEVELS
    STUDY_MODES = STUDY_MODES
    LANGUAGES = {"Tiếng Việt": "Vietnamese", "Tiếng Anh": "English", "Tiếng Việt và Tiếng Anh": "Vietnamese and English"}
    # field -> (thuộc tính ontology, bắt buộc?)
    PROGRAM_INFO = {
        "unit_id": ("managedByUnit", True), "major_id": ("forMajor", True),
        "name_en": ("programNameEn", False), "major_code": ("majorCode", True),
        "level": ("studyLevel", True), "study_mode": ("studyMode", True),
        "duration_years": ("trainingDuration", True), "language": ("teachingLanguage", True),
        "degree_name": ("degreeName", True), "degree_name_en": ("degreeNameEn", False),
        "last_updated": ("lastUpdated", True),
    }

    def program_form_options(self) -> dict:
        """Lựa chọn cho form thông tin chung của CTĐT (đơn vị, ngành, trình độ, hình thức, ngôn ngữ)."""
        graph = self._graph()
        codes_by_major: dict[str, str] = {}
        for program in graph.subjects(RDF.type, BASE.TrainingProgram):  # gợi ý mã ngành đã dùng cho ngành này
            major, code = graph.value(program, BASE.forMajor), graph.value(program, BASE.majorCode)
            if major is not None and code is not None:
                codes_by_major.setdefault(str(major).split("#")[-1], str(code))
        majors = sorted(({"id": str(m).split("#")[-1], "name": str(graph.value(m, BASE.majorName) or str(m).split("#")[-1]),
                          "code": codes_by_major.get(str(m).split("#")[-1]),
                          "specializations": self._major_specializations(graph, m)}
                         for m in graph.subjects(RDF.type, BASE.Major)), key=lambda m: m["name"])
        pair = lambda d: [{"value": k, "label": f"{k} ({v})"} for k, v in d.items()]
        return {"units": self.program_unit_options(), "majors": majors, "levels": pair(self.PROGRAM_LEVELS),
                "study_modes": pair(self.STUDY_MODES), "languages": pair(self.LANGUAGES)}

    SPECIALIZATION_ID = re.compile(r"[A-Z][A-Z0-9_]{1,19}")

    @staticmethod
    def _spec_item(graph: Graph, node) -> dict:
        return {"id": str(node).split("#")[-1], "name": str(graph.value(node, BASE.specializationName) or str(node).split("#")[-1])}

    def _major_specializations(self, graph: Graph, major) -> list[dict]:
        return sorted((self._spec_item(graph, s) for s in graph.objects(major, BASE.hasSpecialization)
                       if (s, RDF.type, BASE.Specialization) in graph), key=lambda x: x["name"])

    def _program_specializations(self, graph: Graph, program) -> list[dict]:
        return sorted((self._spec_item(graph, s) for s in graph.objects(program, BASE.hasProgramSpecialization)),
                      key=lambda x: x["name"])

    def _normalize_program_specializations(self, graph: Graph, raw: dict, major_id: str) -> tuple[list[str], list[dict]] | None:
        """Chuyên ngành của CTĐT: chọn trong các chuyên ngành của ngành, hoặc tạo mới (gắn vào ngành).
        Trả về None nếu yêu cầu không gửi mục này (giữ nguyên)."""
        if "specializations" not in raw and "new_specializations" not in raw: return None
        chosen, new = raw.get("specializations") or [], raw.get("new_specializations") or []
        if not isinstance(chosen, list) or not isinstance(new, list): raise ValueError("INVALID_PROGRAM_INFO:specializations")
        major = BASE[major_id]
        ids: list[str] = []
        for value in chosen:
            spec = str(value or "").strip()
            if (BASE[spec], RDF.type, BASE.Specialization) not in graph: raise ValueError(f"SPECIALIZATION_NOT_FOUND:{spec}")
            if (major, BASE.hasSpecialization, BASE[spec]) not in graph: raise ValueError(f"SPECIALIZATION_NOT_IN_MAJOR:{spec}")
            if spec not in ids: ids.append(spec)
        names = {self._spec_item(graph, s)["name"].casefold(): s for s in graph.objects(major, BASE.hasSpecialization)}
        created = []
        for item in new:
            if not isinstance(item, dict): raise ValueError("INVALID_PROGRAM_INFO:specializations")
            spec = str(item.get("id") or "").strip().upper()
            name = re.sub(r"\s+", " ", str(item.get("name") or "")).strip()[:200]
            if not name: raise ValueError("SPECIALIZATION_NAME_REQUIRED")
            if not self.SPECIALIZATION_ID.fullmatch(spec): raise ValueError(f"INVALID_SPECIALIZATION_ID:{spec}")
            if name.casefold() in names: raise ValueError(f"SPECIALIZATION_NAME_TAKEN:{name}")
            if (BASE[spec], None, None) in graph or any(c["id"] == spec for c in created):
                raise ValueError(f"SPECIALIZATION_ID_TAKEN:{spec}")
            created.append({"id": spec, "name": name}); names[name.casefold()] = BASE[spec]
            ids.append(spec)
        return ids, created

    def _normalize_new_major(self, graph: Graph, raw) -> dict:
        """Ngành mới nhập ngay trong form CTĐT: mã viết tắt và tên đều phải chưa có trong ontology."""
        if not isinstance(raw, dict): raise ValueError("INVALID_PROGRAM_INFO:major_id")
        major = str(raw.get("id") or "").strip().upper()
        name = re.sub(r"\s+", " ", str(raw.get("name") or "")).strip()[:200]
        if not name: raise ValueError("MAJOR_NAME_REQUIRED")
        if not self.SPECIALIZATION_ID.fullmatch(major): raise ValueError(f"INVALID_MAJOR_ID:{major}")
        if any(str(value).strip().casefold() == name.casefold() for value in graph.objects(None, BASE.majorName)):
            raise ValueError(f"MAJOR_NAME_TAKEN:{name}")
        if (BASE[major], None, None) in graph: raise ValueError(f"MAJOR_ID_TAKEN:{major}")
        return {"id": major, "name": name}

    def _normalize_program_info(self, graph: Graph, raw: dict) -> dict:
        """Kiểm tra thông tin chung; trường bắt buộc thiếu -> PROGRAM_INFO_REQUIRED:<trường>."""
        if not isinstance(raw, dict): raise ValueError("INVALID_PROGRAM_INFO:body")
        new_major = self._normalize_new_major(graph, raw["new_major"]) if raw.get("new_major") else None
        if new_major: raw = {**raw, "major_id": new_major["id"]}
        text = lambda key, limit=200: re.sub(r"\s+", " ", str(raw.get(key) or "")).strip()[:limit] or None
        info = {key: text(key) for key in self.PROGRAM_INFO}
        for key, (_, required) in self.PROGRAM_INFO.items():
            if required and info[key] is None: raise ValueError(f"PROGRAM_INFO_REQUIRED:{key}")
        unit = BASE["Unit_" + info["unit_id"]]
        # Đơn vị quản lý CTĐT chỉ ở cấp khoa/trường (đơn vị cấp trên), không phải bộ môn hay khoa trực thuộc trường.
        if ((unit, RDF.type, BASE.Unit) not in graph or graph.value(unit, BASE.isPartOfUnit) is not None
                or str(graph.value(unit, BASE.unitType) or "") not in self.PROGRAM_UNIT_TYPES):
            raise ValueError("INVALID_PROGRAM_INFO:unit_id")
        if not new_major and (BASE[info["major_id"]], RDF.type, BASE.Major) not in graph: raise ValueError("INVALID_PROGRAM_INFO:major_id")
        if not re.fullmatch(r"\d{6,8}", info["major_code"]): raise ValueError("INVALID_PROGRAM_INFO:major_code")
        for key, allowed in (("level", self.PROGRAM_LEVELS), ("study_mode", self.STUDY_MODES), ("language", self.LANGUAGES)):
            if info[key] not in allowed: raise ValueError(f"INVALID_PROGRAM_INFO:{key}")
        try:
            years = float(info["duration_years"].replace(",", "."))
        except ValueError:
            raise ValueError("INVALID_PROGRAM_INFO:duration_years")
        if not 1 <= years <= self.MAX_PROGRAM_SEMESTERS / 2 or not (years * 2).is_integer():
            raise ValueError("INVALID_PROGRAM_INFO:duration_years")
        info["duration_years"] = int(years) if years.is_integer() else years
        month = re.fullmatch(r"(\d{4})-(\d{2})|(\d{1,2})/(\d{4})", info["last_updated"])
        if not month: raise ValueError("INVALID_PROGRAM_INFO:last_updated")
        year, mon = (int(month[1]), int(month[2])) if month[1] else (int(month[4]), int(month[3]))
        if not (1 <= mon <= 12 and 1900 <= year <= 2100): raise ValueError("INVALID_PROGRAM_INFO:last_updated")
        info["last_updated"] = f"{year:04d}-{mon:02d}"
        specs = self._normalize_program_specializations(graph, raw, info["major_id"])
        if specs is not None: info["specializations"], info["new_specializations"] = specs
        if new_major:
            if new_major["id"] in info.get("specializations", []): raise ValueError(f"SPECIALIZATION_ID_TAKEN:{new_major['id']}")
            info["new_major"] = new_major
        return info

    def _ensure_program_info_vocabulary(self, graph: Graph) -> None:
        labels = {"managedByUnit": "đơn vị được giao quản lý", "forMajor": "thuộc ngành đào tạo",
                  "programNameEn": "tên chương trình (tiếng Anh)", "majorCode": "mã số ngành đào tạo",
                  "studyLevel": "trình độ đào tạo", "studyMode": "hình thức đào tạo",
                  "trainingDuration": "thời gian đào tạo (năm)", "teachingLanguage": "ngôn ngữ đào tạo",
                  "degreeName": "tên văn bằng sau tốt nghiệp", "degreeNameEn": "tên văn bằng (tiếng Anh)",
                  "lastUpdated": "thời gian cập nhật CTĐT (YYYY-MM)",
                  "hasProgramSpecialization": "có chuyên ngành (CTĐT đào tạo chuyên ngành này)"}
        for local, label in labels.items():
            kind = OWL.ObjectProperty if local in ("managedByUnit", "forMajor", "hasProgramSpecialization") else OWL.DatatypeProperty
            graph.add((BASE[local], RDF.type, kind)); graph.add((BASE[local], RDFS.label, Literal(label, lang="vi")))

    def _write_program_info(self, graph: Graph, node, info: dict) -> None:
        self._ensure_program_info_vocabulary(graph)
        if info.get("new_major"):
            major = BASE[info["new_major"]["id"]]
            graph.add((major, RDF.type, BASE.Major)); graph.add((major, RDF.type, OWL.NamedIndividual))
            graph.add((major, BASE.majorName, Literal(info["new_major"]["name"])))
        for key, (prop, _) in self.PROGRAM_INFO.items():
            graph.remove((node, BASE[prop], None))
            value = info.get(key)
            if value is None: continue
            if key == "unit_id": graph.add((node, BASE[prop], BASE["Unit_" + value]))
            elif key == "major_id": graph.add((node, BASE[prop], BASE[value]))
            elif key == "duration_years": graph.add((node, BASE[prop], self._num(value)))
            else: graph.add((node, BASE[prop], Literal(value)))
        if "specializations" in info:
            major = BASE[info["major_id"]]
            for item in info.get("new_specializations", []):
                spec = BASE[item["id"]]
                graph.add((spec, RDF.type, BASE.Specialization)); graph.add((spec, RDF.type, OWL.NamedIndividual))
                graph.add((spec, BASE.specializationName, Literal(item["name"])))
                graph.add((major, BASE.hasSpecialization, spec))
            graph.remove((node, BASE.hasProgramSpecialization, None))
            for spec in info["specializations"]: graph.add((node, BASE.hasProgramSpecialization, BASE[spec]))

    def _program_info(self, graph: Graph, node) -> dict:
        info = {}
        for key, (prop, _) in self.PROGRAM_INFO.items():
            value = graph.value(node, BASE[prop])
            if value is None: info[key] = None
            elif key == "unit_id": info[key] = str(value).split("#")[-1].removeprefix("Unit_")
            elif key == "major_id": info[key] = str(value).split("#")[-1]
            elif key == "duration_years": info[key] = float(value) if not float(value).is_integer() else int(float(value))
            else: info[key] = str(value)
        unit = graph.value(node, BASE.managedByUnit); major = graph.value(node, BASE.forMajor)
        info["unit"] = self._unit_info(graph, unit)
        info["major_name"] = str(graph.value(major, BASE.majorName) or "") if major is not None else None
        info["level_en"] = self.PROGRAM_LEVELS.get(info["level"])
        info["study_mode_en"] = self.STUDY_MODES.get(info["study_mode"])
        info["language_en"] = self.LANGUAGES.get(info["language"])
        info["semester_limit"] = self._semester_limit(info["duration_years"])
        info["specializations"] = self._program_specializations(graph, node)
        return info

    def _semester_limit(self, duration_years) -> int:
        """Số học kỳ tối đa của khung: 2 học kỳ mỗi năm đào tạo (CTĐT cũ chưa có thời gian: tối đa 12)."""
        return min(self.MAX_PROGRAM_SEMESTERS, int(float(duration_years) * 2 + 0.5)) if duration_years else self.MAX_PROGRAM_SEMESTERS

    def _normalize_program_courses(self, graph: Graph, courses, sections=None,
                                   semester_limit: int | None = None, allowed_specs: set[str] | None = None) -> tuple[list[dict], list[dict]]:
        """Kiểm tra toàn bộ dữ liệu TRƯỚC khi sửa graph; tín chỉ luôn lấy từ ontology."""
        semester_limit = semester_limit or self.MAX_PROGRAM_SEMESTERS
        if courses is None: courses = []
        if not isinstance(courses, list): raise ValueError("INVALID_PROGRAM_COURSES")
        rows = []
        for raw in courses:
            if not isinstance(raw, dict): raise ValueError("INVALID_PROGRAM_COURSES")
            code = str(raw.get("course_code") or raw.get("code") or "").strip().upper()
            if not code: raise ValueError("INVALID_PROGRAM_COURSES")
            # Một mã học phần chỉ xuất hiện một lần trong một CTĐT, trừ khối II.2: cùng học phần có thể thuộc
            # nhiều chuyên ngành (mỗi chuyên ngành một dòng, vd. bắt buộc ở CN A và tự chọn ở CN B). Kiểm tra bên dưới.
            semester_text = str(raw.get("semester") if raw.get("semester") is not None else "").strip()
            if not re.fullmatch(r"\d{1,2}", semester_text) or not 1 <= int(semester_text) <= semester_limit:
                raise ValueError(f"INVALID_SEMESTER:{code}")
            block = str(raw.get("block") or "").strip().upper()
            if block not in self.BLOCK_NAMES: raise ValueError(f"INVALID_BLOCK:{code}")
            spec = self._specialization(graph, raw.get("specialization"), allowed_specs)
            if spec and block != self.SPECIALIZATION_BLOCK: raise ValueError(f"SPECIALIZATION_ONLY_IN_II2:{code}")
            course = self._course(graph, code)
            if str(graph.value(course, BASE.isArchived) or "false").lower() == "true":
                raise ValueError(f"COURSE_ARCHIVED:{code}")
            kind = raw.get("kind")
            if kind in (None, ""):
                kind = "elective" if (course, RDF.type, BASE.ElectiveCourse) in graph else "required"
            if kind not in self.COURSE_KINDS: raise ValueError(f"INVALID_COURSE_KIND:{code}")
            prereq_mode, prereqs = self._relation_override(graph, code, raw, "prerequisite")
            coreq_mode, coreqs = self._relation_override(graph, code, raw, "corequisite")
            if prereq_mode == "custom" and coreq_mode == "custom" and set(prereqs) & set(coreqs):
                raise ValueError(f"PREREQUISITE_COREQUISITE_CONFLICT:{code},{sorted(set(prereqs) & set(coreqs))[0]}")
            for other in (r for r in rows if r["code"] == code):
                # Chỉ được lặp mã khi cả hai dòng thuộc hai chuyên ngành khác nhau của khối II.2.
                if not (other["specialization"] and spec and other["specialization"] != spec):
                    raise ValueError(f"DUPLICATE_PROGRAM_COURSE:{code}")
                # Học kỳ và tiên quyết/song hành thuộc về học phần trong CTĐT, dùng chung cho mọi chuyên ngành.
                if other["semester"] != int(semester_text): raise ValueError(f"SPECIALIZATION_SEMESTER_MISMATCH:{code}")
                if (other["prerequisite_mode"], other["prerequisites"], other["corequisite_mode"], other["corequisites"]) != \
                        (prereq_mode, prereqs, coreq_mode, coreqs):
                    raise ValueError(f"SPECIALIZATION_RELATION_MISMATCH:{code}")
            rows.append({"code": code, "node": course, "semester": int(semester_text), "kind": kind, "block": block,
                         "specialization": spec, "section_id": self._section_id(block, spec),
                         "credits": self._program_credit(graph, course),
                         "prerequisite_mode": prereq_mode, "prerequisites": prereqs,
                         "corequisite_mode": coreq_mode, "corequisites": coreqs})
        self._check_prerequisite_cycles(graph, rows)

        requirements = {}
        if sections is not None and not isinstance(sections, list): raise ValueError("INVALID_SECTIONS")
        for raw in sections or []:
            if not isinstance(raw, dict): raise ValueError("INVALID_SECTIONS")
            block = str(raw.get("block") or "").strip().upper()
            if block not in self.BLOCK_NAMES: raise ValueError("INVALID_SECTIONS")
            spec = self._specialization(graph, raw.get("specialization"), allowed_specs)
            if spec and block != self.SPECIALIZATION_BLOCK: raise ValueError(f"SPECIALIZATION_ONLY_IN_II2:{spec}")
            sid = self._section_id(block, spec)
            if sid in requirements: raise ValueError(f"DUPLICATE_SECTION:{sid}")
            value = raw.get("elective_required")
            if value in (None, ""): continue  # phần không có tự chọn
            unit = str(raw.get("elective_unit") or self._default_unit(block))
            if unit not in self.UNITS: raise ValueError(f"INVALID_ELECTIVE_UNIT:{sid}")
            try:
                x = float(value)
            except (TypeError, ValueError):
                raise ValueError(f"INVALID_ELECTIVE_REQUIREMENT:{sid}")
            step_ok = x.is_integer() if unit == "courses" else (x * 2).is_integer()
            if not x > 0 or x > 200 or not step_ok: raise ValueError(f"INVALID_ELECTIVE_REQUIREMENT:{sid}")
            requirements[sid] = {"x": x, "unit": unit}

        section_rows = {}
        for row in rows:
            sec = section_rows.setdefault(row["section_id"], {
                "section_id": row["section_id"], "block": row["block"], "block_name": self.BLOCK_NAMES[row["block"]],
                "part": row["block"].split(".")[0], "specialization": row["specialization"],
                "specialization_name": str(graph.value(BASE[row["specialization"]], BASE.specializationName) or "") if row["specialization"] else None,
                "counts_toward_total": row["block"] not in self.NON_CREDIT_BLOCKS,
                "required_courses": [], "elective_courses": []})
            sec["required_courses" if row["kind"] == "required" else "elective_courses"].append(row)
        for sid in requirements:
            if sid not in section_rows or not section_rows[sid]["elective_courses"]:
                raise ValueError(f"ELECTIVE_REQUIREMENT_WITHOUT_COURSES:{sid}")
        result = []
        for sid, sec in sorted(section_rows.items()):
            electives = sec["elective_courses"]
            req = requirements.get(sid)
            if electives and req is None: raise ValueError(f"ELECTIVE_REQUIREMENT_MISSING:{sid}")
            option_credits = sum(r["credits"] for r in electives)
            if req:
                available = len(electives) if req["unit"] == "courses" else option_credits
                # Không thể bắt sinh viên tích lũy nhiều hơn những gì nhóm tự chọn đưa ra.
                if req["x"] > available: raise ValueError(f"ELECTIVE_REQUIREMENT_EXCEEDS_OPTIONS:{sid}")
            result.append({
                **{k: v for k, v in sec.items() if k not in ("required_courses", "elective_courses")},
                "label": self._section_label(sec["block"], sec["specialization_name"]),
                "required_credits": sum(r["credits"] for r in sec["required_courses"]),
                "elective_required": req["x"] if req else None,
                "elective_unit": req["unit"] if req else None,
                "elective_option_credits": option_credits,
                "elective_option_count": len(electives),
                "start_semester": min((r["semester"] for r in electives), default=None),
                "required_courses": sorted(r["code"] for r in sec["required_courses"]),
                "elective_courses": sorted(r["code"] for r in electives),
            })
        return rows, result

    RELATION_MODES = ("catalog", "none", "custom")
    CATALOG_RELATION = {"prerequisite": BASE.hasPrerequisiteCourse, "corequisite": BASE.corequisiteWith}

    def _catalog_relation(self, graph: Graph, course, relation: str) -> list[str]:
        return sorted({str(graph.value(p, BASE.courseCode) or "").strip().upper()
                       for p in graph.objects(course, self.CATALOG_RELATION[relation])} - {""})

    def _relation_override(self, graph: Graph, code: str, raw: dict, relation: str) -> tuple[str, list[str]]:
        """Tiên quyết/song hành của (CTĐT, học phần): 'catalog' dùng quan hệ chung của học phần, 'none' bỏ hẳn,
        'custom' dùng danh sách riêng. Cùng một học phần có thể cần tiên quyết ở CTĐT A nhưng không cần ở CTĐT B."""
        upper = relation.upper()
        mode = str(raw.get(f"{relation}_mode") or "catalog").strip().lower()
        if mode not in self.RELATION_MODES: raise ValueError(f"INVALID_{upper}_MODE:{code}")
        if mode != "custom": return mode, []
        values = raw.get(f"{relation}s") or []
        if isinstance(values, str): values = re.split(r"[\s,;]+", values)
        if not isinstance(values, list): raise ValueError(f"INVALID_{upper}S:{code}")
        codes = []
        for value in values:
            other = str(value or "").strip().upper()
            if not other or other in codes: continue
            if other == code: raise ValueError(f"{upper}_SELF:{code}")
            try:
                node = self._course(graph, other)
            except ValueError:
                raise ValueError(f"{upper}_NOT_FOUND:{code},{other}")
            if str(graph.value(node, BASE.isArchived) or "false").lower() == "true":
                raise ValueError(f"{upper}_ARCHIVED:{code},{other}")
            codes.append(other)
        # Danh sách riêng rỗng nghĩa là không có quan hệ.
        return ("custom", sorted(codes)) if codes else ("none", [])

    def _check_prerequisite_cycles(self, graph: Graph, rows: list[dict]) -> None:
        """Tiên quyết riêng không được tạo vòng (A cần B, B cần … A) khi ghép với tiên quyết chung."""
        override = {r["code"]: r["prerequisites"] for r in rows if r["prerequisite_mode"] != "catalog"}
        if not override: return
        cache: dict[str, list[str]] = {}
        def prereqs(code: str) -> list[str]:
            if code in override: return override[code]
            if code not in cache:
                nodes = list(graph.subjects(BASE.courseCode, Literal(code)))
                cache[code] = self._catalog_relation(graph, nodes[0], "prerequisite") if len(nodes) == 1 else []
            return cache[code]
        for start, direct in sorted(override.items()):
            stack, seen = list(direct), set()
            while stack:
                current = stack.pop()
                if current == start: raise ValueError(f"PREREQUISITE_CYCLE:{start}")
                if current in seen: continue
                seen.add(current); stack.extend(prereqs(current))

    def _program_course_rules(self, graph: Graph, program) -> dict[str, dict]:
        """Tiên quyết/song hành riêng của CTĐT, theo mã học phần (chỉ các học phần có ghi đè)."""
        rules = {}
        for node in graph.objects(program, BASE.hasProgramCourse):
            course = graph.value(node, BASE.ofCourse)
            code = str(graph.value(course, BASE.courseCode) or "").strip().upper() if course is not None else ""
            if not code: continue
            def codes(predicate): return sorted(str(graph.value(c, BASE.courseCode) or "").strip().upper() for c in graph.objects(node, predicate))
            prereq_mode = graph.value(node, BASE.prerequisiteMode); coreq_mode = graph.value(node, BASE.corequisiteMode)
            rules[code] = {"prerequisite_mode": str(prereq_mode) if prereq_mode is not None else "catalog",
                           "prerequisites": codes(BASE.programPrerequisite),
                           "corequisite_mode": str(coreq_mode) if coreq_mode is not None else "catalog",
                           "corequisites": codes(BASE.programCorequisite)}
        return rules

    def _remove_program_course_rules(self, graph: Graph, program) -> None:
        for node in list(graph.objects(program, BASE.hasProgramCourse)):
            graph.remove((node, None, None)); graph.remove((program, BASE.hasProgramCourse, node))

    @classmethod
    def _section_credits(cls, section: dict) -> tuple[float, float]:
        """(bắt buộc, tự chọn phải tích lũy) theo tín chỉ; X theo số học phần không quy đổi được ra tín chỉ."""
        elective = section["elective_required"] if section.get("elective_unit") == "credits" else 0
        return section["required_credits"], float(elective or 0)

    def _program_totals(self, sections: list[dict]) -> dict:
        """Tổng CTĐT = các phần chung (trừ I.4) + phần chuyên ngành (lấy chuyên ngành có tổng lớn nhất)."""
        required = elective = 0.0
        by_spec = {}
        for sec in sections:
            if not sec["counts_toward_total"]: continue
            req, ele = self._section_credits(sec)
            if sec["specialization"]:
                spec = by_spec.setdefault(sec["specialization"], {"name": sec["specialization_name"], "required": 0.0, "elective": 0.0})
                spec["required"] += req; spec["elective"] += ele
            else:
                required += req; elective += ele
        common = required + elective
        totals_by_spec = {k: {"name": v["name"], "total_credits": common + v["required"] + v["elective"],
                              "required_credits": required + v["required"], "elective_credits": elective + v["elective"]}
                          for k, v in sorted(by_spec.items())}
        widest = max(totals_by_spec.values(), key=lambda v: v["total_credits"], default=None)
        return {"total_credits": widest["total_credits"] if widest else common,
                "required_credits": widest["required_credits"] if widest else required,
                "elective_credits": widest["elective_credits"] if widest else elective,
                "common_credits": common, "totals_by_specialization": totals_by_spec}

    def _block_tree(self, sections: list[dict]) -> list[dict]:
        """Cây hiển thị: Phần → Khối → các phần (chung / chuyên ngành)."""
        tree = []
        for part, part_name in self.PARTS.items():
            blocks = []
            for block, name, p in self.KNOWLEDGE_BLOCKS:
                if p != part: continue
                secs = [s for s in sections if s["block"] == block]
                blocks.append({"block": block, "name": name, "counts_toward_total": block not in self.NON_CREDIT_BLOCKS,
                               "sections": sorted(secs, key=lambda s: (s["specialization"] is not None, s["specialization_name"] or ""))})
            tree.append({"part": part, "name": part_name, "blocks": blocks})
        return tree

    def _write_program_curriculum(self, graph: Graph, program, rows: list[dict], sections: list[dict]) -> dict:
        """Thay toàn bộ khung của CTĐT bằng `rows`/`sections` và ghi các tổng tín chỉ vào ontology."""
        self._ensure_curriculum_vocabulary(graph)
        # Học phần ontology ghi 0 TC nhưng có tín chỉ trong khung CTĐT: ghi programCredit (credit giữ nguyên 0)
        # để các truy vấn kiểm tra khung tính lại tổng giống máy chủ.
        for r in rows:
            if r["credits"] != float(graph.value(r["node"], BASE.credit) or 0):
                graph.set((r["node"], BASE.programCredit, self._num(r["credits"])))
        code = self._program_code(graph, program)
        curriculum = BASE["Curriculum_" + code]
        # CTĐT cũ có thể đang dùng chung Curriculum_IT: chỉ gỡ liên kết của CTĐT này, không xóa khung dùng chung.
        for old in list(graph.objects(program, BASE.hasCurriculum)):
            if old != curriculum: graph.remove((program, BASE.hasCurriculum, old))
        for sem in list(graph.objects(curriculum, BASE.hasSemester)):
            if (sem, RDF.type, BASE.ProgramSemester) in graph:
                graph.remove((sem, None, None)); graph.remove((curriculum, BASE.hasSemester, sem))
        for predicate in (BASE.hasCurriculumSection, BASE.hasElectiveGroup):  # hasElectiveGroup: mô hình cũ
            for node in list(graph.objects(program, predicate)):
                graph.remove((node, None, None)); graph.remove((program, predicate, node))
        for predicate in (BASE.totalCredits, BASE.requiredCredits, BASE.electiveCredits,
                          BASE.electiveOptionCredits, BASE.courseCount):
            graph.remove((program, predicate, None)); graph.remove((curriculum, predicate, None))
        self._remove_program_course_rules(graph, program)

        graph.add((curriculum, RDF.type, BASE.Curriculum)); graph.add((curriculum, RDF.type, OWL.NamedIndividual))
        graph.add((program, BASE.hasCurriculum, curriculum))
        # Cùng học phần có thể có nhiều dòng (mỗi chuyên ngành một dòng): ở mức học kỳ/luật chỉ ghi một lần.
        unique = list({r["code"]: r for r in reversed(rows)}.values())[::-1]
        counted = [r for r in unique if r["block"] not in self.NON_CREDIT_BLOCKS and not r["specialization"]]
        last = max((r["semester"] for r in rows), default=0)
        for number in range(1, last + 1):  # cả học kỳ trống ở giữa cũng có tổng = 0
            sem = BASE[f"ProgramSemester_{code}_{number}"]
            in_sem = [r for r in counted if r["semester"] == number]
            required = sum(r["credits"] for r in in_sem if r["kind"] == "required")
            options = sum(r["credits"] for r in in_sem if r["kind"] == "elective")
            graph.add((sem, RDF.type, BASE.ProgramSemester)); graph.add((sem, RDF.type, OWL.NamedIndividual))
            graph.add((sem, BASE.semesterNumber, Literal(number))); graph.add((curriculum, BASE.hasSemester, sem))
            graph.add((sem, BASE.totalCredits, self._num(required + options)))
            graph.add((sem, BASE.requiredCredits, self._num(required)))
            graph.add((sem, BASE.electiveOptionCredits, self._num(options)))
            graph.add((sem, BASE.courseCount, Literal(sum(1 for r in unique if r["semester"] == number))))
        for row in unique:
            sem = BASE[f"ProgramSemester_{code}_{row['semester']}"]
            graph.add((sem, BASE.hasCourse, row["node"]))
            graph.add((sem, BASE.hasRequiredCourse if row["kind"] == "required" else BASE.hasElectiveCourse, row["node"]))
        for row in unique:
            if row.get("prerequisite_mode", "catalog") == "catalog" and row.get("corequisite_mode", "catalog") == "catalog":
                continue
            rule = BASE[f"ProgramCourse_{code}_{re.sub(r'[^A-Za-z0-9]', '_', row['code'])}"]
            graph.add((rule, RDF.type, BASE.ProgramCourse)); graph.add((rule, RDF.type, OWL.NamedIndividual))
            graph.add((program, BASE.hasProgramCourse, rule)); graph.add((rule, BASE.ofCourse, row["node"]))
            for relation, predicate in (("prerequisite", BASE.programPrerequisite), ("corequisite", BASE.programCorequisite)):
                if row[f"{relation}_mode"] == "catalog": continue
                graph.add((rule, BASE[f"{relation}Mode"], Literal(row[f"{relation}_mode"])))
                for other in row[f"{relation}s"]: graph.add((rule, predicate, self._course(graph, other)))
        nodes = {r["code"]: r["node"] for r in rows}
        for sec in sections:
            snode = BASE[f"CurriculumSection_{code}_{sec['section_id']}"]
            graph.add((snode, RDF.type, BASE.CurriculumSection)); graph.add((snode, RDF.type, OWL.NamedIndividual))
            graph.add((program, BASE.hasCurriculumSection, snode))
            graph.add((snode, BASE.knowledgeBlock, Literal(sec["block"])))
            graph.add((snode, BASE.knowledgeBlockName, Literal(sec["block_name"])))
            graph.add((snode, BASE.knowledgePart, Literal(sec["part"])))
            graph.add((snode, BASE.countsTowardTotal, Literal(sec["counts_toward_total"])))
            if sec["specialization"]: graph.add((snode, BASE.forSpecialization, BASE[sec["specialization"]]))
            graph.add((snode, BASE.requiredCredits, self._num(sec["required_credits"])))
            graph.add((snode, BASE.electiveOptionCredits, self._num(sec["elective_option_credits"])))
            graph.add((snode, BASE.electiveOptionCount, Literal(sec["elective_option_count"])))
            if sec["elective_required"] is not None:
                graph.add((snode, BASE.electiveRequirement, self._num(sec["elective_required"])))
                graph.add((snode, BASE.electiveRequirementUnit, Literal(sec["elective_unit"])))
                graph.add((snode, BASE.startSemester, Literal(sec["start_semester"])))
            for c in sec["required_courses"]: graph.add((snode, BASE.hasRequiredCourse, nodes[c]))
            for c in sec["elective_courses"]: graph.add((snode, BASE.hasElectiveCourse, nodes[c]))
        totals = self._program_totals(sections)
        for target in (program, curriculum):
            graph.add((target, BASE.totalCredits, self._num(totals["total_credits"])))
            graph.add((target, BASE.requiredCredits, self._num(totals["required_credits"])))
            graph.add((target, BASE.electiveCredits, self._num(totals["elective_credits"])))
            graph.add((target, BASE.courseCount, Literal(len(unique))))
        return {"program_id": code, "course_count": len(unique), **totals, "sections": sections,
                "courses": [{"course_code": r["code"], "semester": r["semester"], "kind": r["kind"], "block": r["block"],
                             "specialization": r["specialization"], "credits": r["credits"],
                             "prerequisite_mode": r.get("prerequisite_mode", "catalog"), "prerequisites": r.get("prerequisites", []),
                             "corequisite_mode": r.get("corequisite_mode", "catalog"), "corequisites": r.get("corequisites", [])}
                            for r in rows]}

    def _own_sections(self, graph: Graph, program) -> list[dict]:
        sections = []
        for snode in graph.objects(program, BASE.hasCurriculumSection):
            block = str(graph.value(snode, BASE.knowledgeBlock) or "")
            spec_node = graph.value(snode, BASE.forSpecialization)
            spec = str(spec_node).split("#")[-1] if spec_node is not None else None
            spec_name = str(graph.value(spec_node, BASE.specializationName) or spec) if spec_node is not None else None
            x = graph.value(snode, BASE.electiveRequirement)
            counts = graph.value(snode, BASE.countsTowardTotal)
            def codes(predicate): return sorted(str(graph.value(c, BASE.courseCode) or "").strip().upper() for c in graph.objects(snode, predicate))
            sections.append({
                "section_id": self._section_id(block, spec), "block": block, "block_name": self.BLOCK_NAMES.get(block, block),
                "part": block.split(".")[0], "specialization": spec, "specialization_name": spec_name,
                "label": self._section_label(block, spec_name) if block in self.BLOCK_NAMES else block,
                # Literal(False) là "falsy" nên không dùng `or` để đặt mặc định.
                "counts_toward_total": counts is None or str(counts).lower() == "true",
                "required_credits": float(graph.value(snode, BASE.requiredCredits) or 0),
                "elective_required": float(x) if x is not None else None,
                "elective_unit": str(graph.value(snode, BASE.electiveRequirementUnit)) if x is not None else None,
                "elective_option_credits": float(graph.value(snode, BASE.electiveOptionCredits) or 0),
                "elective_option_count": int(graph.value(snode, BASE.electiveOptionCount) or 0),
                "start_semester": int(graph.value(snode, BASE.startSemester)) if x is not None else None,
                "required_courses": codes(BASE.hasRequiredCourse), "elective_courses": codes(BASE.hasElectiveCourse),
            })
        return sorted(sections, key=lambda s: s["section_id"])

    def _own_curriculum_rows(self, graph: Graph, program) -> list[dict] | None:
        """Đọc khung riêng của CTĐT; None nếu CTĐT chưa có khung riêng (dữ liệu cũ).

        Mỗi dòng là một (học phần, phần/chuyên ngành): cùng học phần có thể có nhiều dòng với loại khác nhau."""
        code = self._program_code(graph, program)
        curriculum = BASE["Curriculum_" + code]
        if (program, BASE.hasCurriculum, curriculum) not in graph: return None
        semester_of, kind_of = {}, {}
        for sem in graph.objects(curriculum, BASE.hasSemester):
            if (sem, RDF.type, BASE.ProgramSemester) not in graph: continue
            number = int(graph.value(sem, BASE.semesterNumber) or 0)
            for predicate, kind in ((BASE.hasRequiredCourse, "required"), (BASE.hasElectiveCourse, "elective")):
                for c in graph.objects(sem, predicate): semester_of[c] = number; kind_of[c] = kind
        rows, placed = [], set()
        for snode in graph.objects(program, BASE.hasCurriculumSection):
            block = str(graph.value(snode, BASE.knowledgeBlock) or "")
            spec_node = graph.value(snode, BASE.forSpecialization)
            sid = self._section_id(block, str(spec_node).split("#")[-1] if spec_node is not None else None)
            for predicate, kind in ((BASE.hasRequiredCourse, "required"), (BASE.hasElectiveCourse, "elective")):
                for c in graph.objects(snode, predicate):
                    if c in semester_of:
                        rows.append({"node": c, "semester": semester_of[c], "kind": kind, "section_id": sid}); placed.add(c)
        # Dữ liệu cũ: học phần nằm trong học kỳ nhưng không thuộc phần nào.
        rows.extend({"node": c, "semester": semester_of[c], "kind": kind_of[c], "section_id": None}
                    for c in semester_of if c not in placed)
        return rows

    def set_program_courses(self, actor: str, program_id: str, courses, sections=None) -> dict:
        """Phòng Đào tạo nhập (thay thế) khung CTĐT: học phần (khối, chuyên ngành, bắt buộc/tự chọn,
        học kỳ khuyến nghị) và số X tự chọn của từng phần; tổng tín chỉ được tính và ghi vào ontology."""
        graph = self._graph(); program = self._program(graph, str(program_id or "").strip())
        if str(graph.value(program, BASE.isArchived) or "false").lower() == "true": raise ValueError("PROGRAM_ARCHIVED")
        limit = self._semester_limit(graph.value(program, BASE.trainingDuration))
        rows, secs = self._normalize_program_courses(graph, courses, sections, limit, self._allowed_specializations(graph, program))
        summary = self._write_program_curriculum(graph, program, rows, secs)
        self._publish(graph, actor, "program_courses_updated", summary)
        return summary

    def preview_program_courses(self, program_id: str, courses, sections, student_service) -> dict:
        """Xem trước thay đổi khung CTĐT: kiểm tra như khi lưu nhưng KHÔNG ghi ontology.

        Trả về học phần thêm/bỏ/đổi và số lớp, sinh viên đang theo CTĐT này (sẽ chịu ảnh hưởng khi lưu)."""
        graph = self._graph(); program = self._program(graph, str(program_id or "").strip())
        if str(graph.value(program, BASE.isArchived) or "false").lower() == "true": raise ValueError("PROGRAM_ARCHIVED")
        limit = self._semester_limit(graph.value(program, BASE.trainingDuration))
        rows, secs = self._normalize_program_courses(graph, courses, sections, limit, self._allowed_specializations(graph, program))
        key = lambda code, spec: f"{code}|{spec or ''}"
        new = {key(r["code"], r["specialization"]): r for r in rows}
        old = {key(c["code"], c.get("specialization")): c for sem in self.program_detail(program_id).get("semesters", []) for c in sem.get("courses", [])}
        spec_name = lambda spec: str(graph.value(BASE[spec], BASE.specializationName) or spec) if spec else ""
        def item(k, **extra):
            code, spec = k.split("|", 1)
            course_name = old.get(k, {}).get("name") or str(graph.value(self._course(graph, code), BASE.courseName) or "")
            return {"code": code, "name": course_name + (f" (CN {spec_name(spec)})" if spec else ""), **extra}
        added = [item(c, semester=new[c]["semester"], kind=new[c]["kind"]) for c in sorted(set(new) - set(old))]
        removed = [item(c, semester=old[c].get("semester"), kind=old[c].get("kind")) for c in sorted(set(old) - set(new))]
        changed = []
        for code in sorted(set(new) & set(old)):
            diffs = []
            if old[code].get("semester") != new[code]["semester"]:
                diffs.append(f"học kỳ {old[code].get('semester')} → {new[code]['semester']}")
            if old[code].get("kind") != new[code]["kind"]:
                label = {"required": "bắt buộc", "elective": "tự chọn"}
                diffs.append(f"{label.get(old[code].get('kind'), old[code].get('kind'))} → {label.get(new[code]['kind'])}")
            if (old[code].get("block") or None) != new[code]["block"]:
                diffs.append(f"khối {old[code].get('block') or '—'} → {new[code]['block']}")
            if sorted(old[code].get("prerequisites") or []) != sorted(new[code]["prerequisites"]) and new[code]["prerequisite_mode"] != "catalog":
                diffs.append("tiên quyết riêng thay đổi")
            if diffs: changed.append(item(code, changes=diffs))
        pid = self._program_code(graph, program)
        classes = [{"academic_class": row["academic_class"], "student_count": row["student_count"]}
                   for row in self.list_classes(student_service) if (row.get("program") or {}).get("program_id") == pid]
        total_new = sum(r["credits"] for r in rows if r["block"] not in self.NON_CREDIT_BLOCKS)
        return {"program_id": pid, "added": added, "removed": removed, "changed": changed,
                "course_count": {"before": len(old), "after": len(new)},
                "credits_after": total_new,
                "affected_classes": classes, "affected_students": sum(c["student_count"] for c in classes),
                "has_changes": bool(added or removed or changed)}

    # ---- Phiên bản ontology: mỗi lần lưu đều sao lưu bản trước đó; có thể khôi phục về các bản này ----
    VERSION_PATTERN = re.compile(r"^\d{8}T\d{6}Z_[0-9a-f]{64}$")

    def list_versions(self) -> list[dict]:
        """Các mốc khôi phục (mới nhất trước). Mỗi mốc là trạng thái ontology TRƯỚC một thao tác đã ghi nhật ký."""
        rows, sizes, current = [], self.versions.sizes(), self._hash()
        for record in self._json(self.audit_path, []):
            backup = record.get("backup")  # bản ghi cũ lưu đường dẫn .rdf, bản ghi mới lưu mã phiên bản
            if not backup: continue
            stem = Path(str(backup).replace("\\", "/")).stem
            if not self.VERSION_PATTERN.fullmatch(stem): continue
            size = sizes.get(stem)
            if size is None:
                path = self.legacy_version_dir / f"{stem}.rdf"
                if not path.exists(): continue
                size = path.stat().st_size
            payload = record.get("payload") or {}
            rows.append({"version_id": stem, "at": record.get("at"), "actor": record.get("actor"),
                         "action": record.get("action"), "size_bytes": size,
                         "detail": {k: v for k, v in payload.items() if isinstance(v, (str, int, float, bool)) or v is None},
                         "is_current": record.get("before_hash") == current})
        return list(reversed(rows))

    def restore_version(self, actor: str, version_id: str) -> dict:
        """Khôi phục ontology về một bản sao lưu; bản hiện tại được sao lưu lại nên thao tác này cũng hoàn tác được."""
        version_id = str(version_id or "").strip()
        if not self.VERSION_PATTERN.fullmatch(version_id): raise ValueError("VERSION_NOT_FOUND")
        data = self.versions.get(version_id)
        if data is None:
            path = self.legacy_version_dir / f"{version_id}.rdf"
            if not path.exists(): raise ValueError("VERSION_NOT_FOUND")
            data = path.read_bytes()
        try: graph = Graph().parse(data=data, format="xml")  # bản hỏng thì không thay file đang dùng
        except Exception: raise ValueError("VERSION_CORRUPTED")
        before, backup = self._replace_ontology(data)
        self._graph_cache = graph; self._course_cache = None
        record = {"at": datetime.now(timezone.utc).isoformat(), "actor": actor, "action": "ontology_restored",
                  "before_hash": before, "after_hash": self._hash(), "backup": backup,
                  "payload": {"restored_version": version_id}}
        audit = self._json(self.audit_path, []); audit.append(record); self._write_json(self.audit_path, audit)
        return record

    def create_program(self, actor: str, program_id: str, name: str, info: dict | None = None) -> dict:
        """Tạo CTĐT hoàn toàn trống (khung riêng, 0 học phần) kèm thông tin chung (đơn vị, ngành, mã ngành,
        trình độ, hình thức, thời gian, ngôn ngữ, văn bằng, thời gian cập nhật); học phần thêm sau."""
        program_id = str(program_id or "").strip().upper(); name = str(name or "").strip()
        if not program_id or not name or not program_id.replace("_", "").replace("-", "").isalnum(): raise ValueError("INVALID_PROGRAM")
        graph = self._graph(); node = BASE["TrainingProgram_" + program_id]
        if (node, RDF.type, BASE.TrainingProgram) in graph: raise ValueError("PROGRAM_ALREADY_EXISTS")
        details = self._normalize_program_info(graph, info) if info is not None else None
        graph.add((node, RDF.type, BASE.TrainingProgram)); graph.add((node, BASE.programCode, Literal(program_id)))
        graph.add((node, BASE.programName, Literal(name))); graph.add((node, BASE.isArchived, Literal(False)))
        if details: self._write_program_info(graph, node, details)
        summary = self._write_program_curriculum(graph, node, [], [])
        record = self._publish(graph, actor, "program_created", {"name": name, **(details or {}), **summary})
        return {**record, "curriculum": summary}

    def delete_program(self, actor: str, program_id: str) -> dict:
        """Xóa hẳn một CTĐT khỏi ontology. Chỉ cho phép khi không còn lớp/sinh viên nào theo học
        (followsTrainingProgram); khung dùng chung với CTĐT khác (vd. Curriculum_IT) được giữ lại."""
        graph = self._graph(); program = self._program(graph, str(program_id or "").strip())
        code = self._program_code(graph, program)
        followers = sorted(str(s).split("#")[-1] for s in graph.subjects(BASE.followsTrainingProgram, program))
        if followers: raise ValueError(f"PROGRAM_IN_USE:{len(followers)}")
        removed_curricula = []
        for curriculum in list(graph.objects(program, BASE.hasCurriculum)):
            shared = any(other != program for other in graph.subjects(BASE.hasCurriculum, curriculum))
            if shared: continue
            for sem in list(graph.objects(curriculum, BASE.hasSemester)):
                if (sem, RDF.type, BASE.ProgramSemester) in graph: graph.remove((sem, None, None))
            graph.remove((curriculum, None, None)); graph.remove((None, None, curriculum))
            removed_curricula.append(str(curriculum).split("#")[-1])
        for predicate in (BASE.hasCurriculumSection, BASE.hasElectiveGroup, BASE.hasProgramCourse):
            for node in list(graph.objects(program, predicate)):
                graph.remove((node, None, None))
        name = str(graph.value(program, BASE.programName) or "")
        graph.remove((program, None, None)); graph.remove((None, None, program))
        record = {"program_id": code, "name": name, "removed_curricula": removed_curricula}
        self._publish(graph, actor, "program_deleted", record)
        return record

    def update_program(self, actor: str, program_id: str, name: str, info: dict | None = None) -> dict:
        """Đổi tên CTĐT; nếu có `info` thì cập nhật cả thông tin chung."""
        program_id, name = str(program_id or "").strip(), str(name or "").strip()
        if not name: raise ValueError("INVALID_PROGRAM_NAME")
        graph = self._graph(); node = self._program(graph, program_id)
        details = None
        if info is not None:
            details = self._normalize_program_info(graph, info)
            # Rút ngắn thời gian đào tạo không được làm "rơi" các học phần ở học kỳ sau cùng.
            own = self._own_curriculum_rows(graph, node) or []
            last = max((r["semester"] for r in own), default=0)
            if last > self._semester_limit(details["duration_years"]): raise ValueError(f"DURATION_TOO_SHORT:{last}")
            if "specializations" in details:
                # Không bỏ chuyên ngành khỏi CTĐT khi khung còn học phần của chuyên ngành đó.
                for section in graph.objects(node, BASE.hasCurriculumSection):
                    spec = graph.value(section, BASE.forSpecialization)
                    if spec is None or str(spec).split("#")[-1] in details["specializations"]: continue
                    if any(graph.objects(section, BASE.hasCourse)) or any(graph.objects(section, BASE.hasRequiredCourse)) \
                            or any(graph.objects(section, BASE.hasElectiveCourse)):
                        raise ValueError(f"SPECIALIZATION_IN_USE:{str(spec).split('#')[-1]}")
        graph.set((node, BASE.programName, Literal(name)))
        if details: self._write_program_info(graph, node, details)
        return self._publish(graph, actor, "program_updated", {"program_id": program_id, "name": name, **(details or {})})

    def archive_program(self, actor: str, program_id: str) -> dict:
        graph = self._graph(); node = self._program(graph, str(program_id).strip())
        graph.set((node, BASE.isArchived, Literal(True)))
        return self._publish(graph, actor, "program_archived", {"program_id": str(program_id).strip().upper()})

    def restore_program(self, actor: str, program_id: str) -> dict:
        graph = self._graph(); node = self._program(graph, str(program_id).strip())
        graph.set((node, BASE.isArchived, Literal(False)))
        return self._publish(graph, actor, "program_restored", {"program_id": str(program_id).strip().upper()})

    UNASSIGNED_CLASS = "Chưa xếp lớp"
    CLASS_PATTERN = re.compile(r"[0-9A-Za-z][0-9A-Za-z._\- ]{1,31}")

    def _audit(self, actor: str, action: str, payload: dict) -> None:
        audit = self._json(self.audit_path, [])
        audit.append({"at": datetime.now(timezone.utc).isoformat(), "actor": actor, "action": action, "payload": payload})
        self._write_json(self.audit_path, audit)

    def assign_students_to_class(self, actor: str, student_service, academic_class, student_ids) -> dict:
        """Xếp (hoặc bỏ xếp, nếu lớp trống) một nhóm sinh viên vào lớp hành chính."""
        target = str(academic_class or "").strip() or self.UNASSIGNED_CLASS
        if target != self.UNASSIGNED_CLASS and not self.CLASS_PATTERN.fullmatch(target):
            raise ValueError("INVALID_CLASS_CODE")
        if target != self.UNASSIGNED_CLASS and self.is_class_locked(target): raise ValueError("CLASS_LOCKED")
        ids = [str(sid).strip() for sid in (student_ids or []) if str(sid).strip()]
        if not ids or len(ids) > 500: raise ValueError("STUDENT_IDS_REQUIRED")
        previous = {sid: (student_service.get_student(sid).academic_class if student_service.get_student(sid) else None) for sid in ids}
        updated = student_service.set_academic_class(ids, target)
        record = {"academic_class": target, "student_ids": updated,
                  "previous_classes": {sid: previous.get(sid) for sid in updated if previous.get(sid)}}
        self._audit(actor, "students_class_assigned", record)
        return record

    # ---- Danh mục lớp hành chính (quản trị viên tạo; mỗi lớp thuộc một khoa/trường quản lý)
    CLASS_UNIT_TYPES = ("Faculty", "School")

    def class_unit_options(self) -> list[dict]:
        """Đơn vị quản lý lớp: chỉ khoa/trường cấp 1 (không gồm khoa trực thuộc trường, bộ môn, trung tâm)."""
        return [{"id": row["id"], "name": row["name"], "type": row["type"], "path": row["name"]}
                for row in self._unit_rows() if not row["parent_id"] and row["type"] in self.CLASS_UNIT_TYPES]

    def class_registry(self) -> list[dict]: return self._json(self.class_registry_path, [])

    COHORT_OFFSET = 1958  # năm nhập học 2023 ↔ khóa 65

    @classmethod
    def max_cohort(cls) -> int: return datetime.now().year - cls.COHORT_OFFSET + 1

    @classmethod
    def _check_cohort(cls, cohort) -> int:
        try: value = int(str(cohort).strip())
        except (TypeError, ValueError): raise ValueError("INVALID_COHORT")
        if not 50 <= value <= cls.max_cohort(): raise ValueError("INVALID_COHORT")
        return value

    @staticmethod
    def _cohort_from_code(code: str) -> int | None:
        match = re.match(r"(\d{2})\.", code)
        return int(match.group(1)) if match else None

    @staticmethod
    def _class_nodes(graph: Graph, academic_class: str) -> list:
        """Mọi node đại diện cho một lớp hành chính: node chuẩn Class_<mã> và node AcademicClass cũ
        đặt tên khác nhưng có classCode/nhãn trùng mã lớp (ví dụ #67.KHMT nhập tay trong ontology)."""
        canonical = BASE["Class_" + re.sub(r"[^A-Za-z0-9]", "_", academic_class)]
        nodes = [canonical]
        for node in graph.subjects(RDF.type, BASE.AcademicClass):
            code = str(graph.value(node, BASE.classCode) or graph.value(node, RDFS.label) or "").strip()
            if node != canonical and code == academic_class:
                nodes.append(node)
        return nodes

    def _class_program(self, graph: Graph, academic_class: str) -> dict | None:
        nodes = self._class_nodes(graph, academic_class)
        program = next((p for n in nodes for p in [graph.value(n, BASE.followsTrainingProgram)] if p is not None), None)
        if program is None: return None
        return {"program_id": self._program_code(graph, program), "name": str(graph.value(program, BASE.programName) or "")}

    def class_program(self, academic_class: str) -> dict | None:
        """CTĐT (mã, tên) đang gán cho lớp hành chính; None nếu lớp chưa được gán."""
        return self._class_program(self._graph(), str(academic_class or "").strip())

    def student_program_id(self, student_id: str, academic_class: str | None) -> str | None:
        """Mã CTĐT của chính sinh viên, xác định giống engine gợi ý; không lấy CTĐT khác thay thế."""
        from backend.app.services.recommendation.program_curriculum import ProgramCurriculumMixin
        graph = self._graph()
        node = ProgramCurriculumMixin.program_node_for(SimpleNamespace(graph=graph), student_id, academic_class)
        if node is not None: return self._program_code(graph, node)
        program = self.class_program(academic_class)
        return program["program_id"] if program else None

    def class_program_name(self, academic_class: str) -> str | None:
        """Tên CTĐT đang gán cho lớp hành chính (None nếu lớp chưa được gán)."""
        program = self._class_program(self._graph(), str(academic_class or "").strip())
        if not program: return None
        # Tên tiếng Việt đầy đủ: bỏ phần ghi chú tiếng Anh ở cuối, ví dụ "(Special Information Technology Programme)".
        name = re.sub(r"\s*\([\x00-\x7f]*\)\s*$", "", program["name"]).strip()
        return name or program["name"] or program["program_id"]

    def list_classes(self, student_service) -> list[dict]:
        """Lớp đã đăng ký cộng với lớp cũ chỉ có trong dữ liệu sinh viên (chưa có đơn vị quản lý)."""
        graph = self._graph(); registered = {row["academic_class"]: row for row in self.class_registry()}
        counts: dict[str, int] = {}
        for st in student_service.get_all_students():
            code = str(st.academic_class or "").strip()
            if code and code != self.UNASSIGNED_CLASS: counts[code] = counts.get(code, 0) + 1
        rows = []; color = {u["id"]: i for i, u in enumerate(self.class_unit_options())}
        # Lớp đã khai báo trong ontology (AcademicClass) nhưng chưa có sinh viên và chưa đăng ký đơn vị quản lý
        # (vd. 65.HTTT, 65.TTMMT) vẫn phải hiện để gán CTĐT / cố vấn.
        in_ontology = {str(graph.value(node, BASE.classCode) or "").strip() for node in graph.subjects(RDF.type, BASE.AcademicClass)}
        in_ontology.discard("")
        for code in sorted(set(registered) | set(counts) | in_ontology):
            reg = registered.get(code)
            unit = self._unit_info(graph, BASE["Unit_" + reg["unit_id"]]) if reg else None
            if unit: unit["color"] = color.get(unit["id"], 0)  # mỗi khoa/trường một màu badge cố định
            cohort = reg.get("cohort") if reg else None
            rows.append({"academic_class": code, "unit": unit, "registered": reg is not None,
                         "cohort": cohort if cohort is not None else self._cohort_from_code(code),
                         "locked": bool(reg and reg.get("locked")),
                         "student_count": counts.get(code, 0), "program": self._class_program(graph, code),
                         "created_at": reg.get("created_at") if reg else None})
        return rows

    def class_exists(self, student_service, academic_class: str) -> bool:
        code = str(academic_class or "").strip()
        return any(row["academic_class"] == code for row in self.list_classes(student_service))

    def create_class(self, actor: str, academic_class: str, unit_id: str, cohort=None) -> dict:
        code = str(academic_class or "").strip()
        if code == self.UNASSIGNED_CLASS or not self.CLASS_PATTERN.fullmatch(code): raise ValueError("INVALID_CLASS_CODE")
        graph = self._graph(); unit_id = str(unit_id or "").strip()
        if not unit_id: raise ValueError("UNIT_REQUIRED")
        node = BASE["Unit_" + unit_id]
        if (node, RDF.type, BASE.Unit) not in graph: raise ValueError("UNIT_NOT_FOUND")
        if str(graph.value(node, BASE.unitType) or "") not in self.CLASS_UNIT_TYPES or graph.value(node, BASE.isPartOfUnit) is not None:
            raise ValueError("UNIT_NOT_ALLOWED")
        rows = self.class_registry()
        if any(row["academic_class"].lower() == code.lower() for row in rows): raise ValueError("CLASS_EXISTS")
        cohort = self._check_cohort(cohort) if cohort not in (None, "") else self._cohort_from_code(code)
        if cohort is None: raise ValueError("COHORT_REQUIRED")
        record = {"academic_class": code, "unit_id": unit_id, "cohort": cohort, "created_by": actor,
                  "created_at": datetime.now(timezone.utc).isoformat()}
        rows.append(record); self._write_json(self.class_registry_path, rows)
        self._audit(actor, "class_created", record)
        return record

    def _class_unit(self, unit_id: str) -> str:
        unit_id = str(unit_id or "").strip(); graph = self._graph()
        if not unit_id: raise ValueError("UNIT_REQUIRED")
        node = BASE["Unit_" + unit_id]
        if (node, RDF.type, BASE.Unit) not in graph: raise ValueError("UNIT_NOT_FOUND")
        if str(graph.value(node, BASE.unitType) or "") not in self.CLASS_UNIT_TYPES or graph.value(node, BASE.isPartOfUnit) is not None:
            raise ValueError("UNIT_NOT_ALLOWED")
        return unit_id

    def update_class(self, actor: str, student_service, academic_class: str, unit_id: str, cohort=None) -> dict:
        """Đổi khoa/trường và khóa; với lớp cũ chưa đăng ký thì đăng ký lớp kèm đơn vị."""
        code = str(academic_class or "").strip(); unit_id = self._class_unit(unit_id)
        cohort = self._check_cohort(cohort) if cohort not in (None, "") else None
        if not self.class_exists(student_service, code): raise ValueError("CLASS_NOT_FOUND")
        rows = self.class_registry(); row = next((r for r in rows if r["academic_class"] == code), None)
        if row is None:
            row = {"academic_class": code, "created_by": actor, "created_at": datetime.now(timezone.utc).isoformat()}; rows.append(row)
        row["unit_id"] = unit_id
        if cohort is not None: row["cohort"] = cohort
        elif row.get("cohort") is None and self._cohort_from_code(code) is not None: row["cohort"] = self._cohort_from_code(code)
        self._write_json(self.class_registry_path, rows)
        self._audit(actor, "class_updated", {"academic_class": code, "unit_id": unit_id, "cohort": row.get("cohort")})
        return row

    def set_class_locked(self, actor: str, academic_class: str, locked: bool) -> dict:
        """Khóa lớp: không xếp thêm sinh viên và không đổi CTĐT cho tới khi mở khóa."""
        code = str(academic_class or "").strip(); rows = self.class_registry()
        row = next((r for r in rows if r["academic_class"] == code), None)
        if row is None: raise ValueError("CLASS_NOT_FOUND")
        row["locked"] = bool(locked)
        self._write_json(self.class_registry_path, rows); self._audit(actor, "class_locked" if locked else "class_unlocked", {"academic_class": code})
        return row

    def is_class_locked(self, academic_class: str) -> bool:
        code = str(academic_class or "").strip()
        return any(r["academic_class"] == code and r.get("locked") for r in self.class_registry())

    def delete_class(self, actor: str, student_service, academic_class: str) -> None:
        code = str(academic_class or "").strip()
        rows = self.class_registry(); kept = [row for row in rows if row["academic_class"] != code]
        if len(kept) == len(rows): raise ValueError("CLASS_NOT_FOUND")
        if any(str(st.academic_class or "").strip() == code for st in student_service.get_all_students()): raise ValueError("CLASS_HAS_STUDENTS")
        self._write_json(self.class_registry_path, kept)
        self._audit(actor, "class_deleted", {"academic_class": code})

    def apply_program_to_class(self, actor: str, program_id: str, academic_class: str) -> dict:
        """Gán CTĐT cho một lớp hành chính và mọi sinh viên thuộc lớp đó trong ontology (followsTrainingProgram)."""
        academic_class = str(academic_class or "").strip()
        if not self.CLASS_PATTERN.fullmatch(academic_class): raise ValueError("INVALID_CLASS_CODE")
        if self.is_class_locked(academic_class): raise ValueError("CLASS_LOCKED")
        graph = self._graph()
        program = self._program(graph, program_id)
        if str(graph.value(program, BASE.isArchived) or "false").lower() == "true": raise ValueError("PROGRAM_ARCHIVED")
        class_nodes = self._class_nodes(graph, academic_class)
        class_node = class_nodes[0]
        registered = any(row["academic_class"] == academic_class for row in self.class_registry())
        if not registered and len(class_nodes) == 1 and (class_node, None, None) not in graph \
                and (None, BASE.belongsToAcademicClass, class_node) not in graph:
            raise ValueError("CLASS_NOT_FOUND")
        previous = self._class_program(graph, academic_class)
        members = sorted({m for n in class_nodes for m in graph.subjects(BASE.belongsToAcademicClass, n)}, key=str)
        # Graph.set thay giá trị cũ: mỗi lớp (mọi node của lớp, kể cả node cũ đặt tên khác) và sinh viên
        # của lớp chỉ theo đúng một CTĐT; nếu chỉ gán node chuẩn thì lớp sẽ hiện ở hai CTĐT.
        for node in [*class_nodes, *members]:
            graph.set((node, BASE.followsTrainingProgram, program))
        prog_code = str(graph.value(program, BASE.programCode) or program).split("#")[-1]
        record = {"program_id": prog_code, "academic_class": academic_class, "students_updated": len(members),
                  "previous_program_id": previous["program_id"] if previous else None}
        self._publish(graph, actor, "program_applied_to_class", record)
        return record

    def assignments(self) -> list[dict]: return self._json(self.assignment_path, [])

    def assign_advisor(self, actor: str, advisor_username: str, academic_class: str) -> dict:
        advisor_username, academic_class = str(advisor_username or "").strip(), str(academic_class or "").strip()
        if not advisor_username or not academic_class: raise ValueError("ADVISOR_AND_CLASS_REQUIRED")
        # A class has one active advisor; assigning again replaces the previous advisor.
        rows = [row for row in self.assignments() if row["academic_class"] != academic_class]
        record = {"advisor_username": advisor_username, "academic_class": academic_class,
                  "assigned_by": actor, "assigned_at": datetime.now(timezone.utc).isoformat()}
        rows.append(record); self._write_json(self.assignment_path, rows)
        audit = self._json(self.audit_path, []); audit.append({"at": record["assigned_at"], "actor": actor, "action": "advisor_class_assigned", "payload": record})
        self._write_json(self.audit_path, audit); return record

    def revoke_advisor(self, actor: str, advisor_username: str, academic_class: str) -> None:
        rows = self.assignments(); kept = [row for row in rows if not (row["advisor_username"] == advisor_username and row["academic_class"] == academic_class)]
        if len(kept) == len(rows): raise ValueError("ASSIGNMENT_NOT_FOUND")
        self._write_json(self.assignment_path, kept)
