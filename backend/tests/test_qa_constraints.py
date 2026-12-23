"""Mọi đề xuất của chatbot phải luôn thỏa: tiên quyết, song hành, kỳ mở, kỳ khuyến nghị (trừ khi xin học vượt) và tổng tín chỉ <= 27."""
import json
from pathlib import Path

import pytest

from backend.app.config import Config
from backend.app.models.student import StudentProfile
from backend.app.qa import find_acceleration, find_substitutes
from backend.app.qa.constraints import check_selection, require_valid, with_corequisites
from backend.app.services.ontology_evidence_service import EvidenceSourceError, OntologyEvidenceService
from backend.app.services.recommendation_engine import RecommendationEngine
from experiments.qa_benchmark import verify_gold

STUDENTS = [json.loads(l) for l in (Path(verify_gold.__file__).parent / "students.jsonl").read_text(encoding="utf-8").splitlines()]


@pytest.fixture(scope="module")
def engine():
    return RecommendationEngine(Config.ONTOLOGY_PATH)


@pytest.fixture(scope="module")
def service(engine):
    return OntologyEvidenceService(Config.ONTOLOGY_PATH, graph=engine.graph)


def student(ref):
    return next(s for s in STUDENTS if s["ref"] == ref)


@pytest.fixture(scope="module")
def sv(engine):
    return verify_gold.profile(student("S-CNTT_2023-CNPM-3"))


def test_max_credit_cap_is_27(engine):
    assert engine.max_credits == 27


def test_check_selection_flags_each_kind_of_violation(engine, service, sv):
    ahead = find_acceleration(engine, service, sv, service.ontology_version)
    early = next(c.code for c in ahead.candidates)                                 # môn kỳ sau, đủ điều kiện nếu xin học vượt
    bad = check_selection(engine, sv, [early])                                     # học vượt mà không xin học vượt
    assert not bad.ok and any(v.startswith("not_eligible") and "recommended_semester" in v for v in bad.violations)
    assert not any("recommended_semester" in v for v in check_selection(engine, sv, [early], allow_ahead=True).violations)
    with pytest.raises(EvidenceSourceError, match="QA_PLAN_CONSTRAINT_VIOLATION"):
        require_valid(engine, sv, [early])
    many = [c for c, d in engine.course_data.items() if d.get("credit")][:20]
    assert sum(engine.course_data[c]["credit"] for c in many) > 27
    assert any(v.startswith("credit_limit") for v in check_selection(engine, sv, many, allow_ahead=True).violations)


def test_not_passed_prerequisite_is_a_violation(engine):
    """Sinh viên mới (chưa đạt gì) không thể đăng ký môn cần tiên quyết."""
    fresh = verify_gold.profile(student("S-CNTT_2023-CNPM-1"))
    fresh = StudentProfile(**{**fresh.__dict__, "passed_courses": [], "current_semester": 1})
    needs = next(c for c, d in engine.course_data.items() if d.get("prereqs") and d.get("recommended_sem") == 2)
    bad = check_selection(engine, fresh, [needs], allow_ahead=True)
    assert not bad.ok and any(v.startswith("not_eligible") for v in bad.violations)


def test_with_corequisites_adds_unpassed_corequisite(engine, sv):
    code = next(c for c, d in engine.course_data.items() if d.get("corequisites"))
    full = with_corequisites(engine, sv, [code])
    assert code in full and set(engine.course_data[code]["corequisites"]) <= set(full) | set(sv.passed_courses)


def test_substitute_never_suggests_ahead_or_over_cap(engine, service, sv):
    for code in ("INS336", "SOT352", "TRE312", "INT6209"):
        try:
            result = find_substitutes(engine, service, sv, code, service.ontology_version)
        except EvidenceSourceError:
            continue
        for cand in result.candidates:
            assert cand.timing == "on_schedule" and cand.plan_credits_after <= 27
        assert all(r.rules for r in result.rejected)
        ahead = [r for r in result.rejected if "recommended_semester" in r.rules]
        assert not ({r.code for r in ahead} & {c.code for c in result.candidates})


def test_acceleration_plans_and_operations_respect_cap(engine, service, sv):
    result = find_acceleration(engine, service, sv, service.ontology_version, 24)
    assert result.baseline_credits <= 27 and result.accelerated_credits <= 24
    assert all(c.plan_credits_if_added <= 27 for c in result.candidates if c.fits_with_baseline)
    every = [c.code for c in result.candidates]
    if sum(c.plan_credits_if_added - result.baseline_credits for c in result.candidates) + result.baseline_credits > result.credit_max:
        with pytest.raises(EvidenceSourceError, match="QA_PLAN_CONSTRAINT_VIOLATION"):
            result.operations(every)
    unfit = [c.code for c in result.candidates if not c.fits_with_baseline]
    if unfit:
        with pytest.raises(EvidenceSourceError, match="candidate_does_not_fit"):
            result.operations(unfit[:1])


def test_exhaustive_audit_finds_no_violation(engine, service):
    sample = [student(r) for r in ("S-CNTT_2023-CNPM-1", "S-CNTT_2023-CNPM-3", "S-CNTT_CLC_2023-NA-3", "S-HTTTQL_2021-NA-3", "S-KHMT_2026-KHDL-3")]
    assert verify_gold.exhaustive_audit(engine, service, service.ontology_version, sample, limit_per_student=6) == []


def test_independent_compliance_checker_detects_violations():
    verify_gold.REF = verify_gold.Reference(Config.ONTOLOGY_PATH)
    s = student("S-CNTT_2023-CNPM-1")
    program = verify_gold.REF.programs[s["program_id"]]
    entries = program.entries(s["spec_id"])
    ref = verify_gold.REF
    late = next(c for c, e in entries.items() if e["semester"] and e["semester"] >= 6 and c not in program.overrides
                and any(p in entries for p in ref.courses[c]["prereqs"]))
    problems = verify_gold.compliance([late], s, allow_ahead=False, label="x")
    assert any("khuyến nghị" in p for p in problems) and any("tiên quyết" in p for p in problems)
    heavy = [c for c in entries if verify_gold.REF.courses[c]["credits"] >= 3][:12]
    assert any("27" in p for p in verify_gold.compliance(heavy, s, allow_ahead=True, label="x"))
    assert any("trùng" in p for p in verify_gold.compliance(["INS326", "INS326"], s, allow_ahead=True, label="x"))
