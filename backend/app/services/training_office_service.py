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

from rdflib import Graph, Literal, Namespace, RDF, RDFS, URIRef, OWL

from backend.app.services.source_lock import exclusive_source_lock

BASE = Namespace("http://www.semanticweb.org/henrydao/ontologies/2025/7/TrainingProgramOntology#")

UNSET = object()  # "không gửi trường này" khác với "xóa giá trị"
LEVELS = ("Đại học", "Sau đại học", "Cao đẳng", "Vừa học vừa làm")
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
    def __init__(self, ontology_path: str | Path, data_dir: str | Path, artifact_dir: str | Path):
        self.ontology_path = Path(ontology_path).resolve()
        self.data_dir = Path(data_dir).resolve()
        self.artifact_dir = Path(artifact_dir).resolve() / "ontology_versions"
        self.assignment_path = self.data_dir / "advisor_class_assignments.json"
        self.audit_path = self.data_dir / "training_office_audit.json"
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

    def _publish(self, graph: Graph, actor: str, action: str, payload: dict) -> dict:
        before = self._hash()
        # The graph came from a successful parse, so its own serialisation is well-formed;
        # skipping the re-parse saves several seconds per save (the backup keeps the previous file).
        data = graph.serialize(format="xml", encoding="utf-8")
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        self.artifact_dir.mkdir(parents=True, exist_ok=True)
        backup = self.artifact_dir / f"{stamp}_{before.removeprefix('sha256:')}.rdf"
        with exclusive_source_lock(self.ontology_path):
            backup.write_bytes(self.ontology_path.read_bytes())
            with NamedTemporaryFile(dir=self.ontology_path.parent, delete=False) as handle:
                handle.write(data); temp = Path(handle.name)
            os.replace(temp, self.ontology_path)
        after = self._hash()
        self._graph_cache = graph
        self._course_cache = None
        record = {"at": datetime.now(timezone.utc).isoformat(), "actor": actor, "action": action,
                  "before_hash": before, "after_hash": after, "backup": str(backup), "payload": payload}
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
        if self.course_catalog_path.exists():
            self._course_cache = self._json(self.course_catalog_path, [])
            if self._course_cache:
                return self._course_cache
        graph = self._graph()
        rows = []
        for course in graph.subjects(BASE.courseCode, None):
            code = str(graph.value(course, BASE.courseCode) or "").strip().upper()
            if code:
                rows.append({"code": code, "name": str(graph.value(course, BASE.courseName) or "").strip(),
                             "credits": float(graph.value(course, BASE.credit) or 0),
                             "archived": str(graph.value(course, BASE.isArchived) or "false").lower() == "true"})
        self._course_cache = sorted(rows, key=lambda item: item["code"])
        self._write_json(self.course_catalog_path, self._course_cache)
        return self._course_cache

    def course_detail(self, course_code: str) -> dict:
        code = str(course_code or "").strip().upper()
        # Selecting a result must be instant; the prebuilt catalog contains the
        # relationship view needed by the editor, so avoid RDF parsing here.
        if self._graph_cache is None and self.course_catalog_path.exists():
            for row in self._json(self.course_catalog_path, []):
                if row.get("code") == code:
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
                "credits": float(graph.value(course, BASE.credit) or 0), "prerequisites": prerequisites,
                "corequisites": corequisites, "required_by": required_by, "prerequisite_chain": chain,
                "course_type": course_type, "recommended_semester": semester_text.removeprefix("Semester") or None,
                "open_semester_type": int(graph.value(course, BASE.openSemesterType) or 0) or None,
                "curriculum": curriculum,
                "name_en": str(graph.value(course, BASE.courseNameEn) or ""),
                "level": str(graph.value(course, BASE.trainingLevel) or ""),
                "unit": self._unit_info(graph, graph.value(course, BASE.managedByUnit)),
                "archived": str(graph.value(course, BASE.isArchived) or "false").lower() == "true"}

    # ---- Đơn vị quản lý học phần (trường / khoa / bộ môn / trung tâm) ----
    def _append_ontology_text(self, fragment: str, actor: str, action: str, payload: dict) -> dict:
        """Chèn thêm khối RDF/XML vào cuối file ontology mà không serialize lại toàn bộ (diff git nhỏ, có sao lưu)."""
        before = self._hash()
        text = self.ontology_path.read_text(encoding="utf-8")
        marker = text.rfind("</rdf:RDF>")
        if marker < 0: raise ValueError("ONTOLOGY_FORMAT_UNSUPPORTED")
        updated = text[:marker] + fragment + text[marker:]
        Graph().parse(data=updated.encode("utf-8"), format="xml")  # kiểm tra hợp lệ trước khi thay file
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        self.artifact_dir.mkdir(parents=True, exist_ok=True)
        backup = self.artifact_dir / f"{stamp}_{before.removeprefix('sha256:')}.rdf"
        with exclusive_source_lock(self.ontology_path):
            backup.write_bytes(self.ontology_path.read_bytes())
            with NamedTemporaryFile(dir=self.ontology_path.parent, delete=False) as handle:
                handle.write(updated.encode("utf-8")); temp = Path(handle.name)
            os.replace(temp, self.ontology_path)
        self._graph_cache = None
        record = {"at": datetime.now(timezone.utc).isoformat(), "actor": actor, "action": action,
                  "before_hash": before, "after_hash": self._hash(), "backup": str(backup), "payload": payload}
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

    def _validate_course_meta(self, graph: Graph, name_en, level, unit_id) -> None:
        """Kiểm tra trước khi sửa graph để lỗi không để lại dữ liệu dở dang trong bộ nhớ đệm."""
        if name_en is not UNSET and len(str(name_en or "").strip()) > 200: raise ValueError("INVALID_COURSE_DATA")
        if level is not UNSET and level not in (None, ""): self._check_level(level)
        if unit_id is not UNSET and unit_id not in (None, ""): self._unit(graph, unit_id)

    def _apply_course_meta(self, graph: Graph, course, name_en, level, unit_id) -> None:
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
            "levels": list(LEVELS), "units": self.unit_options(),
        }

    def create_course(self, actor: str, course_code: str, name: str, credits, name_en=None, level=None,
                      unit_id=None, prerequisites=(), corequisites=()) -> dict:
        """Create the shared course catalog entry; CTĐT owns its semester placement."""
        course_code = str(course_code or "").strip().upper()
        name = str(name or "").strip()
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
                unit_id if unit_id is not None else UNSET)
        self._validate_course_meta(graph, *meta)

        course = BASE[course_code]
        graph.add((course, RDF.type, BASE.Course))
        graph.add((course, RDF.type, OWL.NamedIndividual))
        graph.add((course, BASE.courseCode, Literal(course_code)))
        graph.add((course, BASE.courseName, Literal(name)))
        graph.add((course, BASE.credit, Literal(credits)))
        self._apply_course_meta(graph, course, *meta)
        for node in prereq_nodes: graph.add((course, BASE.hasPrerequisiteCourse, node))
        for node in coreq_nodes:
            graph.add((course, BASE.corequisiteWith, node)); graph.add((node, BASE.corequisiteWith, course))
        self._publish(graph, actor, "course_created", {
            "course_code": course_code, "name": name, "name_en": str(name_en or ""), "credits": credits,
            "level": level, "unit_id": unit_id,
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
                      name_en=UNSET, level=UNSET, unit_id=UNSET) -> dict:
        graph = self._graph(); course = self._course(graph, course_code)
        name = str(name or "").strip()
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
        self._validate_course_meta(graph, name_en, level, unit_id)
        graph.set((course, BASE.courseName, Literal(name)))
        graph.set((course, BASE.credit, Literal(credits)))
        self._apply_course_meta(graph, course, name_en, level, unit_id)
        graph.remove((course, BASE.hasPrerequisiteCourse, None))
        for node in prereq_nodes: graph.add((course, BASE.hasPrerequisiteCourse, node))
        # Keep corequisite links symmetric while replacing the selected course's links.
        old_coreqs = list(graph.objects(course, BASE.corequisiteWith))
        graph.remove((course, BASE.corequisiteWith, None))
        for node in old_coreqs: graph.remove((node, BASE.corequisiteWith, course))
        for node in coreq_nodes:
            graph.add((course, BASE.corequisiteWith, node)); graph.add((node, BASE.corequisiteWith, course))
        self._publish(graph, actor, "course_updated", {"course_code": course_code.upper(), "name": name,
                      "credits": credits, "prerequisites": [code_of for code_of in (str(graph.value(n, BASE.courseCode)) for n in prereq_nodes)],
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
            dependents = sorted({str(graph.value(node, BASE.courseCode)).strip().upper()
                                 for node in graph.subjects(BASE.hasPrerequisiteCourse, course)
                                 if str(graph.value(node, BASE.isArchived) or "false").lower() != "true"})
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

    def list_programs(self) -> list[dict]:
        graph = self._graph(); rows = []
        catalog = self.list_courses()
        default_courses_count = len(catalog)
        default_credits_count = sum(float(c.get("credits", 0)) for c in catalog)
        for subject in graph.subjects(RDF.type, BASE.TrainingProgram):
            prog_id = str(graph.value(subject, BASE.programCode) or subject).split("#")[-1]
            followers = list(graph.subjects(BASE.followsTrainingProgram, subject))
            classes_count = len([s for s in followers if not str(s).split("#")[-1].startswith("SV_")])
            students_count = len([s for s in followers if str(s).split("#")[-1].startswith("SV_")])
            rows.append({
                "program_id": prog_id,
                "name": str(graph.value(subject, BASE.programName) or ""),
                "archived": str(graph.value(subject, BASE.isArchived) or "false").lower() == "true",
                "course_count": default_courses_count,
                "total_credits": default_credits_count,
                "semesters_count": 8,
                "classes_count": classes_count,
                "students_count": students_count
            })
        return sorted(rows, key=lambda item: item["program_id"])

    def program_detail(self, program_id: str) -> dict:
        graph = self._graph()
        node = self._program(graph, program_id)
        name = str(graph.value(node, BASE.programName) or "")
        archived = str(graph.value(node, BASE.isArchived) or "false").lower() == "true"
        prog_code = str(graph.value(node, BASE.programCode) or program_id).split("#")[-1]

        followers = list(graph.subjects(BASE.followsTrainingProgram, node))
        raw_classes = [str(s).split("#")[-1] for s in followers if not str(s).split("#")[-1].startswith("SV_")]
        students_count = len([s for s in followers if str(s).split("#")[-1].startswith("SV_")])
        
        classes = []
        for c_code in sorted(raw_classes):
            display = c_code.replace("Class_", "").replace("_", ".")
            classes.append({"code": c_code, "name": display})

        semesters = []
        all_courses = []
        credit_by_type = {}
        type_labels = {
            "FoundationCourse": "Cơ sở ngành",
            "CoreCourse": "Chuyên ngành bắt buộc",
            "ElectiveCourse": "Chuyên ngành tự chọn",
            "GeneralEducationCourse": "Đại cương",
            "GraduationCourse": "Tốt nghiệp",
            "PhysicalEducationCourse": "Giáo dục thể chất"
        }

        for sem_i in range(1, 9):
            sem_node = BASE[f"Semester{sem_i}"]
            sem_courses = []
            for c in graph.subjects(BASE.recommendedInSemester, sem_node):
                code = str(graph.value(c, BASE.courseCode) or "").strip().upper()
                c_name = str(graph.value(c, BASE.courseName) or "").strip()
                creds = float(graph.value(c, BASE.credit) or 0)
                types = [str(t).split("#")[-1] for t in graph.objects(c, RDF.type)]
                c_type = next((t for t in ["CoreCourse", "FoundationCourse", "GeneralEducationCourse", "ElectiveCourse", "GraduationCourse", "PhysicalEducationCourse"] if t in types), "Course")
                prereqs = sorted([str(graph.value(p, BASE.courseCode) or "").strip().upper() for p in graph.objects(c, BASE.hasPrerequisiteCourse)])
                coreqs = sorted([str(graph.value(p, BASE.courseCode) or "").strip().upper() for p in graph.objects(c, BASE.corequisiteWith)])
                
                credit_by_type[c_type] = credit_by_type.get(c_type, 0.0) + creds

                item = {
                    "code": code,
                    "name": c_name,
                    "credits": creds,
                    "type": c_type,
                    "type_label": type_labels.get(c_type, "Học phần"),
                    "prerequisites": prereqs,
                    "corequisites": coreqs,
                    "semester": sem_i
                }
                sem_courses.append(item)
                all_courses.append(item)

            sem_courses.sort(key=lambda x: x["code"])
            sem_creds = sum(x["credits"] for x in sem_courses)
            semesters.append({
                "semester": sem_i,
                "title": f"Học kỳ {sem_i}",
                "course_count": len(sem_courses),
                "total_credits": sem_creds,
                "courses": sem_courses
            })

        total_credits = sum(s["total_credits"] for s in semesters)

        formatted_type_distribution = [
            {"type": k, "label": type_labels.get(k, k), "credits": v, "percentage": round((v / total_credits) * 100, 1) if total_credits > 0 else 0}
            for k, v in sorted(credit_by_type.items(), key=lambda x: x[1], reverse=True) if v > 0
        ]

        return {
            "program_id": prog_code,
            "name": name,
            "archived": archived,
            "total_courses": len(all_courses),
            "total_credits": total_credits,
            "semesters_count": len(semesters),
            "semesters": semesters,
            "classes_count": len(classes),
            "students_count": students_count,
            "classes": classes,
            "credit_by_type": formatted_type_distribution
        }

    def create_program(self, actor: str, program_id: str, name: str) -> dict:
        program_id = str(program_id or "").strip().upper(); name = str(name or "").strip()
        if not program_id or not name or not program_id.replace("_", "").replace("-", "").isalnum(): raise ValueError("INVALID_PROGRAM")
        graph = self._graph(); node = BASE["TrainingProgram_" + program_id]
        if (node, RDF.type, BASE.TrainingProgram) in graph: raise ValueError("PROGRAM_ALREADY_EXISTS")
        graph.add((node, RDF.type, BASE.TrainingProgram)); graph.add((node, BASE.programCode, Literal(program_id)))
        graph.add((node, BASE.programName, Literal(name))); graph.add((node, BASE.isArchived, Literal(False)))
        graph.add((node, BASE.hasCurriculum, BASE.Curriculum_IT))
        return self._publish(graph, actor, "program_created", {"program_id": program_id, "name": name})

    def update_program(self, actor: str, program_id: str, name: str) -> dict:
        program_id, name = str(program_id or "").strip(), str(name or "").strip()
        if not name: raise ValueError("INVALID_PROGRAM_NAME")
        graph = self._graph(); node = self._program(graph, program_id)
        graph.set((node, BASE.programName, Literal(name)))
        return self._publish(graph, actor, "program_updated", {"program_id": program_id, "name": name})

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
        ids = [str(sid).strip() for sid in (student_ids or []) if str(sid).strip()]
        if not ids or len(ids) > 500: raise ValueError("STUDENT_IDS_REQUIRED")
        previous = {sid: (student_service.get_student(sid).academic_class if student_service.get_student(sid) else None) for sid in ids}
        updated = student_service.set_academic_class(ids, target)
        record = {"academic_class": target, "student_ids": updated,
                  "previous_classes": {sid: previous.get(sid) for sid in updated if previous.get(sid)}}
        self._audit(actor, "students_class_assigned", record)
        return record

    def apply_program_to_class(self, actor: str, program_id: str, academic_class: str) -> dict:
        """Gán CTĐT cho một lớp hành chính và mọi sinh viên thuộc lớp đó trong ontology (followsTrainingProgram)."""
        academic_class = str(academic_class or "").strip()
        if not self.CLASS_PATTERN.fullmatch(academic_class): raise ValueError("INVALID_CLASS_CODE")
        graph = self._graph()
        program = self._program(graph, program_id)
        if str(graph.value(program, BASE.isArchived) or "false").lower() == "true": raise ValueError("PROGRAM_ARCHIVED")
        class_node = BASE["Class_" + re.sub(r"[^A-Za-z0-9]", "_", academic_class)]
        if (class_node, None, None) not in graph and (None, BASE.belongsToAcademicClass, class_node) not in graph:
            raise ValueError("CLASS_NOT_FOUND")
        members = sorted(set(graph.subjects(BASE.belongsToAcademicClass, class_node)), key=str)
        for node in [class_node, *members]:
            graph.set((node, BASE.followsTrainingProgram, program))
        prog_code = str(graph.value(program, BASE.programCode) or program).split("#")[-1]
        record = {"program_id": prog_code, "academic_class": academic_class, "students_updated": len(members)}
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
