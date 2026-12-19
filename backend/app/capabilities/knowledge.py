"""Create a knowledge snapshot from the loaded RDF and engine configuration."""
from hashlib import sha256
import json
from pathlib import Path

from backend.app.schemas import (CourseInfo, ElectiveGroupPolicy, ElectiveQuota, KnowledgeContext, KnowledgeSnapshot,
    KnowledgeVersion, PlanningRequest, PolicyManifest, StudentSnapshot, ToolCallContext, ToolError, ToolResult)
from backend.app.services.ontology_evidence_service import OntologyEvidenceService
from backend.app.services.recommendation.constants import english_waived_levels
from backend.app.services.recommendation_engine import RecommendationEngine
from backend.app.services.source_manifest_service import resolve_source_manifest
from backend.app.validation.prerequisite_rule import RULE_VERSION
from .student_context import NEXT_TERM_ID
from ._envelope import fail, now, ok


def load_knowledge_context(context: ToolCallContext, request: PlanningRequest, student: StudentSnapshot,
                           engine: RecommendationEngine, evidence: OntologyEvidenceService) -> ToolResult[KnowledgeContext]:
    """Load catalog facts from the engine and bind them to the RDF content version."""
    started = now()
    try:
        if request.target_term_id != NEXT_TERM_ID:
            raise ValueError("TARGET_TERM_UNSUPPORTED")
        if Path(engine.ontology_path).resolve().as_uri() != evidence.source_ref:
            raise ValueError("ONTOLOGY_SOURCE_MISMATCH")
        source_manifest = resolve_source_manifest()
        policy = {"min": engine.min_credits, "max": engine.max_credits, "quotas": engine.elective_quotas,
                  "source_manifest_hash": source_manifest.content_hash}
        # Khung CTĐT riêng (nếu sinh viên theo CTĐT đã được Phòng Đào tạo nhập khung): danh sách
        # học phần và nhóm tự chọn theo tín chỉ. Chỉ thêm vào policy khi có để hash cũ không đổi.
        program = engine.program_curriculum_for(student.student_id, getattr(student, "academic_class", None)) if hasattr(engine, "program_curriculum_for") else None
        # Chỉ dùng khung của chính CTĐT sinh viên theo học; không lấy khung của CTĐT khác (kể cả CNTT) thay thế.
        if program is None and hasattr(engine, "curriculum_framework_kind") and getattr(engine, "graph", None) is not None:
            if engine.curriculum_framework_kind(student.student_id, getattr(student, "academic_class", None)) is None:
                raise ValueError("PROGRAM_CURRICULUM_MISSING: sinh viên chưa thuộc CTĐT nào có khung chương trình "
                                 f"(lớp {getattr(student, 'academic_class', None) or 'chưa xếp lớp'})")
        groups, bridges, outside_prereqs = (), {}, {}
        failed_codes = set(student.failed_courses)
        passed_codes = set(student.completed_courses) - failed_codes
        waived = english_waived_levels(passed_codes, failed_codes)
        if waived:  # chỉ thêm khi có, để hash của các sinh viên khác không đổi
            policy["waived_english_levels"] = sorted(waived)
        if program:
            # Chỉ phần chung + phần của chuyên ngành sinh viên (specialization_id là URI ontology của chuyên ngành).
            spec = str(student.specialization_id or "").split("#")[-1] or None
            # Học phần có nhiều mục theo chuyên ngành: lấy mục ứng với chuyên ngành của sinh viên.
            program = {**program, "courses": {c: next((v for v in e.get("variants", [e]) if v["specialization"] == spec), None)
                                              or next((v for v in e.get("variants", [e]) if not v["specialization"]), None)
                                              for c, e in program["courses"].items()}}
            program["courses"] = {c: e for c, e in program["courses"].items() if e is not None}
            groups = tuple(ElectiveGroupPolicy(group_id=gid, name=g["name"], required_credits=g["required"], unit=g["unit"],
                course_credits={c: float(engine.course_data.get(c, {}).get("credit", 0) or 0) for c in sorted(g["courses"])})
                for gid, g in sorted(program["groups"].items())
                if g["courses"] and (not g["specialization"] or g["specialization"] == spec))
            policy["program"] = {"program_id": program["program_id"], "courses": sorted(program["courses"]),
                                 "groups": [g.model_dump(mode="json") for g in groups]}
            # Tiên quyết/song hành riêng của CTĐT (chỉ thêm khi có, để hash của CTĐT không ghi đè giữ nguyên).
            course_rules = {c: {k: e[k] for k in ("prereqs", "coreqs") if e.get(k) is not None}
                            for c, e in sorted(program["courses"].items()) if e.get("prereqs") is not None or e.get("coreqs") is not None}
            if course_rules:
                policy["program"]["course_rules"] = course_rules
            framework_codes = frozenset(program["courses"])
            # Bậc tiếng Anh học bổ sung (chỉ thêm vào policy khi có, để hash của các sinh viên khác không đổi).
            program, bridges = engine.with_english_bridge(program, passed_codes, failed_codes)
            if bridges:
                policy["program"]["bridge_courses"] = dict(sorted(bridges.items()))
            outside_prereqs = {c: tuple(sorted(codes)) for c in sorted(program["courses"])
                               if (codes := engine.out_of_program_prereqs(c, program))}
            if outside_prereqs:
                policy["program"]["out_of_program_prerequisites"] = {c: list(v) for c, v in outside_prereqs.items()}
        # Kỳ mở theo khung CTĐT của sinh viên (mọi học phần của khung) và theo luật học lại (học phần đang rớt).
        offering_types, offering_sources = {}, {}
        if hasattr(engine, "course_offering_types"):
            failed = {c for c in student.failed_courses if c in engine.course_data}
            for code in sorted((set(program["courses"]) & set(engine.course_data) if program else set()) | failed):
                types, sources = engine.course_offering_types(code, program, code in failed)
                offering_types[code], offering_sources[code] = tuple(sorted(types)), sources
            if offering_types:
                policy["course_offerings"] = {c: {"types": list(offering_types[c]), "sources": list(offering_sources[c])}
                                              for c in offering_types}
        policy_hash = "sha256:" + sha256(json.dumps(policy, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        versions = KnowledgeVersion(student_version=student.student_version,
            curriculum_version=student.curriculum_id, ontology_version=evidence.ontology_version,
            rule_version=RULE_VERSION, offering_version=policy_hash)
        codes = frozenset(engine.course_data)
        curriculum_codes = frozenset(c for c in framework_codes if c in engine.course_data) if program else codes
        knowledge = KnowledgeSnapshot(snapshot_id="knowledge-" + policy_hash.removeprefix("sha256:")[:16],
            versions=versions, captured_at=started, curriculum_id=student.curriculum_id,
            target_term_id=request.target_term_id, ontology_ref=evidence.source_ref,
            rules_ref="standard-academic-v3", offerings_ref=policy_hash,
            target_semester_type=1 if (student.current_semester + 1) % 2 else 2,
            curriculum_courses=curriculum_codes,
            bridge_courses=tuple({"course_code": c, "target_course": t} for c, t in sorted(bridges.items())),
            program_id=program["program_id"] if program else None,
            elective_groups=groups,
            course_offering_types=offering_types, course_offering_sources=offering_sources,
            # Do not assert an empty prior-study baseline. Reuse the available,
            # versioned prerequisite relation from ontology_v23; a distinct policy
            # source is still declared unavailable in source_manifest.json.
            waived_courses=waived,
            out_of_program_prerequisites=outside_prereqs,
            prior_study_requirements=tuple({"course_code": code,
                "required_courses": tuple(p for p in (engine._effective_prereqs(code, program) if program
                                                      else engine.course_data[code].get("prereqs", ())) if p not in waived)} for code in sorted(codes)),
            elective_quotas=tuple(ElectiveQuota(category=k, max_courses=v) for k, v in sorted(engine.elective_quotas.items())),
            source_manifest=source_manifest)
        # Học kỳ khuyến nghị theo CTĐT của sinh viên: mỗi CTĐT xếp học phần ở học kỳ riêng (vd. SOT320 ở HK2 của
        # CNTT-CLC nhưng HK3 của khung chung); giống bộ sinh phương án và bước xếp hạng.
        def recommended(code, info):
            entry = program["courses"].get(code) if program else None
            if entry is not None:
                return _semester(engine._program_entry_semester(program, entry))
            return _semester(info.get("recommended_sem"))
        catalog = tuple(CourseInfo(course_code=code, credits=float(info.get("credit", 0)),
                                   course_name=str(info.get("name") or code),
                                   recommended_semester=recommended(code, info))
                        for code, info in sorted(engine.course_data.items()))
        manifest = PolicyManifest(manifest_id="policy-" + policy_hash.removeprefix("sha256:")[:16], version="engine-policy-v1",
            content_hash=policy_hash, curriculum_id=student.curriculum_id, target_term_id=request.target_term_id,
            has_catalog=True, has_prerequisite=True, has_corequisite=True, has_prior_study=False,
            has_category=True, has_offering=True, has_recommended_semester=True,
            credit_min=engine.min_credits, credit_max=engine.max_credits,
            credit_rule_id="recommendation-engine-credit-bounds", credit_rule_version="v1")
        return ok(context, "load_knowledge_context", KnowledgeContext(knowledge_snapshot=knowledge, catalog=catalog,
            policy_manifest=manifest), started_at=started, knowledge_versions=versions,
            source_refs=(evidence.source_ref, policy_hash, source_manifest.manifest_ref))
    except Exception as exc:
        return fail(context, "load_knowledge_context", ToolError(code="KNOWLEDGE_CONTEXT_ERROR", message=str(exc)), started_at=started)


def _semester(value) -> int | None:
    """Recommended semester as stored by the engine; 99/absent means unknown."""
    try:
        semester = int(value)
    except (TypeError, ValueError):
        return None
    return semester if 1 <= semester <= 12 else None
