"""Kiểm thử lớp hiểu câu hỏi (ý định + liên kết thực thể), điều phối tool và WHY_PLAN."""
import copy
import json

import pytest
from rdflib import Graph, Literal, URIRef

from backend.app.agent.pipeline import AgentPipeline
from backend.app.config import Config
from backend.app.models.student import StudentProfile
from backend.app.qa import (EntityLinker, HybridParser, QAContext, QAToolRouter, RuleBasedParser, explain_plan, normalize)
from backend.app.qa import understanding as U
from backend.app.schemas import PlanningRequest
from backend.app.services.ontology_evidence_service import BASE, CODE, EvidenceSourceError, OntologyEvidenceService
from backend.app.services.recommendation_engine import RecommendationEngine
from test_agent_pipeline_fast import FixtureEngine, FixtureStudents


@pytest.fixture(scope="module")
def engine():
    return RecommendationEngine(Config.ONTOLOGY_PATH)


@pytest.fixture(scope="module")
def service(engine):
    return OntologyEvidenceService(Config.ONTOLOGY_PATH, graph=engine.graph)


@pytest.fixture(scope="module")
def linker(engine):
    return EntityLinker(engine.course_data)


@pytest.fixture(scope="module")
def student():
    return StudentProfile(student_id="QA_U", name="t", year_admitted=2023, major="Công nghệ thông tin",
                          specialization="Công nghệ phần mềm", current_semester=3, academic_class="65_TTMMT")


def kinds(parsed):
    return [i.intent for i in parsed.intents]


# ------------------------------------------------------------------ normalize / linker
def test_normalize_strips_accents_and_d_bar():
    assert normalize("  Đồ án   Cơ sở NGÀNH?! ") == "do an co so nganh"


def test_linker_finds_code_and_name_longest_first(engine, linker):
    code = next(c for c, d in engine.course_data.items() if len(normalize(d["name"])) > 8)
    name = engine.course_data[code]["name"]
    by_name = linker.link(f"cho tôi biết về {name.upper()}")
    assert code in {m.code for m in by_name} | {c for m in by_name for c in m.candidates}
    by_code = linker.link(f"môn {code.lower()} là gì")
    assert by_code[0].code == code and by_code[0].method == "code"


def test_linker_ignores_unknown_codes_and_does_not_invent(linker):
    assert linker.link("môn ZZZ9999 thế nào") == ()


def test_linker_prefers_program_scope_on_duplicate_names():
    data = {"A1": {"name": "Thực tập"}, "B1": {"name": "Thực tập"}}
    got = EntityLinker(data, frozenset({"B1"})).link("em học thực tập")[0]
    assert got.code == "B1"
    amb = EntityLinker(data).link("em học thực tập")[0]
    assert amb.code is None and amb.ambiguous and amb.candidates == ("A1", "B1")


# ------------------------------------------------------------------ ý định
@pytest.mark.parametrize("question,expected", [
    ("Muốn học môn Toán rời rạc cần hoàn thành môn nào?", [U.COURSE_INFO]),
    ("Em còn thiếu những học phần gì để tốt nghiệp?", [U.GRAD_GAP]),
    ("Nếu rớt môn Toán rời rạc thì ảnh hưởng những môn nào?", [U.IMPACT]),
    ("Vì sao Agent đề xuất kế hoạch này?", [U.WHY_PLAN]),
    ("Kì sau tôi học những môn nào? Vì sao?", [U.PLAN_REQUEST, U.WHY_PLAN]),
    ("Kì sau tôi học những môn nào vì sao", [U.PLAN_REQUEST, U.WHY_PLAN]),
    ("Tôi không thích học môn Toán rời rạc thì thay bằng môn nào?", [U.SUBSTITUTE]),
    ("Tôi có thể học vượt những môn nào?", [U.ACCELERATE]),
    ("hôm nay trời đẹp quá", [U.UNKNOWN]),
])
def test_rule_intents(linker, question, expected):
    assert kinds(RuleBasedParser(linker).parse(question)) == expected


def test_course_info_fields_are_extracted(engine, linker):
    code = next(iter(engine.course_data))
    p = RuleBasedParser(linker).parse(f"{code} mấy tín chỉ, môn tiên quyết và song hành là gì?").primary
    assert p.intent == U.COURSE_INFO and set(p.fields) == {"credits", "prerequisites", "corequisites"}
    allf = RuleBasedParser(linker).parse(f"cho tôi biết thông tin môn {code}").primary
    assert allf.fields == U.INFO_FIELDS


def test_params_credits_and_planning_constraints(engine, linker):
    code = next(c for c, d in engine.course_data.items() if len(normalize(d["name"])) > 8)
    acc = RuleBasedParser(linker).parse("học vượt lên 24 tín chỉ được không").primary
    assert acc.params["target_credits"] == 24
    plan = RuleBasedParser(linker).parse(f"lập kế hoạch kì sau 18 tín chỉ, tôi không muốn học {code}").primary
    assert plan.intent == U.PLAN_REQUEST
    assert plan.params["target_credits"] == 18 and plan.params["avoided_courses"] == [code]


def test_pronoun_uses_context_and_missing_course_is_not_guessed(engine, linker):
    code = next(iter(engine.course_data))
    ctx = QAContext(last_codes=(code,))
    assert RuleBasedParser(linker).parse("cho tôi mô tả môn đó", ctx).primary.course_codes == (code,)
    assert RuleBasedParser(linker).parse("cho tôi mô tả môn đó").primary.course_codes == ()


# ------------------------------------------------------------------ LLM parser
def test_llm_parser_only_used_when_rules_are_weak_and_is_validated(engine, linker):
    code = next(c for c, d in engine.course_data.items() if len(normalize(d["name"])) > 8)
    name = engine.course_data[code]["name"]
    calls = []

    def llm(prompt):
        calls.append(prompt)
        return json.dumps({"intents": [{"intent": "COURSE_INFO", "course_mentions": [name], "fields": ["credits"]}]})

    hybrid = HybridParser(linker, llm)
    hybrid.parse("Em còn thiếu gì để tốt nghiệp?")
    assert calls == []                                   # luật đã hiểu: không gọi LLM, không tốn token
    parsed = hybrid.parse(f"{name} nặng không")          # luật không hiểu ý định -> hỏi LLM
    assert len(calls) == 1 and parsed.parser == "llm"
    assert parsed.primary.intent == U.COURSE_INFO and code in {c for m in parsed.primary.mentions for c in m.candidates}
    assert "QA_U" not in calls[0] and calls[0].rstrip().endswith('"')       # chỉ gửi câu hỏi


@pytest.mark.parametrize("bad", [
    "not json",
    json.dumps({"intents": [{"intent": "DELETE_ALL"}]}),
    json.dumps({"intents": [{"intent": "IMPACT", "course_mentions": ["môn không có trong câu hỏi"]}]}),
    json.dumps({"intents": []}),
])
def test_llm_garbage_falls_back_to_rules(linker, bad):
    parsed = HybridParser(linker, lambda _p: bad).parse("hôm nay trời đẹp quá")
    assert parsed.parser == "rules(fallback)" and kinds(parsed) == [U.UNKNOWN]


def test_llm_exception_falls_back_to_rules(linker):
    def boom(_p):
        raise TimeoutError
    assert HybridParser(linker, boom).parse("trời đẹp").parser == "rules(fallback)"


# ------------------------------------------------------------------ router
def test_router_dispatches_to_real_tools(engine, service, student):
    router = QAToolRouter(engine, service)
    ctx = QAContext()
    gap = router.answer(student, "Em còn thiếu những học phần gì để tốt nghiệp?", ctx)
    assert gap.outcomes[0].status == "ok" and gap.outcomes[0].tool == "find_graduation_gap"
    assert gap.outcomes[0].result.program_id == "CNTT_2023"
    impact = router.answer(student, "Nếu rớt môn Toán rời rạc thì ảnh hưởng những môn nào?", ctx)
    assert impact.outcomes[0].status == "ok" and impact.outcomes[0].result.failed_course == "SOT332"
    info = router.answer(student, "cho tôi mô tả và chuẩn đầu ra môn đó", ctx)       # "môn đó" lấy từ ngữ cảnh
    assert info.outcomes[0].status == "ok" and info.outcomes[0].result.code == "SOT332"
    assert info.parsed.primary.fields == ("description", "outcomes")


def test_router_asks_instead_of_guessing(engine, service, student):
    router = QAToolRouter(engine, service)
    assert router.answer(student, "nếu rớt thì sao").outcomes[0].status == "needs_clarification"
    assert router.answer(student, "trời đẹp quá").outcomes[0].status == "unsupported"


def test_router_plan_request_is_routed_not_executed(engine, service, student):
    resp = QAToolRouter(engine, service).answer(student, "Kì sau tôi học những môn nào? Vì sao?")
    plan, why = resp.outcomes
    assert plan.status == "route_to_pipeline" and plan.result is None
    assert why.status == "needs_plan" and why.error_code == "WHY_PLAN_NO_EXPLANATIONS"


def test_router_ambiguous_name_asks_for_choice(engine, service, student):
    router = QAToolRouter(engine, service)
    router.engine = type("E", (), {"course_data": {"A1": {"name": "Thực tập"}, "B1": {"name": "Thực tập"}},
                                   "program_node_for": lambda *_: None,
                                   "_program_for_profile": lambda *_: None})()
    outcome = router.answer(student, "thông tin môn thực tập").outcomes[0]
    assert outcome.status == "needs_clarification" and outcome.clarification["candidates"] == ["A1", "B1"]


# ------------------------------------------------------------------ WHY_PLAN
@pytest.fixture()
def run(tmp_path):
    source = tmp_path / "students.json"
    source.write_text(json.dumps([{"student_id": "SV001"}]), encoding="utf-8")
    ontology = tmp_path / "why.rdf"
    graph = Graph()
    course = URIRef(BASE + "A")
    graph.add((course, CODE, Literal("A")))
    graph.add((course, URIRef(BASE + "hasCredit"), Literal(3)))
    graph.add((course, URIRef(BASE + "isRequiredForMajor"), URIRef(BASE + "CNTT")))
    graph.add((course, URIRef(BASE + "openSemesterType"), Literal(1)))
    graph.serialize(ontology, format="xml")
    svc = OntologyEvidenceService(ontology)
    result = AgentPipeline(FixtureStudents(source), FixtureEngine(ontology), svc).run_planning_flow(
        PlanningRequest(request_id="why", student_id="SV001", target_term_id="next-term", goal="on_time", target_credits=3))
    assert result["explanations"]
    return result, svc.ontology_version


def test_explain_plan_returns_stored_claims_with_evidence(run):
    result, version = run
    out = explain_plan(result, version)
    stored = {c["claim_id"]: c for e in result["explanations"]["explanations"] for c in e["claims"]}
    assert out.is_recommended and out.courses == (("A", 3.0),)
    assert [c.kind for c in out.claims] == ["course_classification", "validation", "risk", "ranking"]
    for claim in out.claims:                        # nguyên văn claim đã lưu, không viết lại
        assert claim.text == stored[claim.claim_id]["text"]
        assert claim.evidence_ids and claim.source_refs and claim.decision_ids
    assert out.ranking_hash == result["explanations"]["ranking_hash"] and out.evidence_ids
    assert out.knowledge_versions["ontology_version"] == version


def test_explain_plan_for_one_course(run):
    result, version = run
    out = explain_plan(result, version, course_code="a")
    assert out.focus_course == "A" and [c.kind for c in out.claims] == ["course_classification"]
    with pytest.raises(EvidenceSourceError, match="WHY_PLAN_COURSE_NOT_IN_PLAN"):
        explain_plan(result, version, course_code="ZZZ999")


def test_explain_plan_is_fail_closed(run):
    result, version = run
    cases = {}
    r = copy.deepcopy(result); r["explanations"] = None; cases["WHY_PLAN_NO_EXPLANATIONS"] = r
    r = copy.deepcopy(result); r["explanations"]["explanations"][0]["claims"] = []; cases["WHY_PLAN_EXPLANATION_INVALID"] = r
    r = copy.deepcopy(result); r["ranking"] = None; cases["WHY_PLAN_NO_RANKING"] = r
    r = copy.deepcopy(result); r["ranking"]["selected_plans"][0]["strategy"] = "safe"
    r["ranking"]["ranking_version"] = "tampered"; cases["WHY_PLAN_RANKING_HASH_MISMATCH"] = r
    r = copy.deepcopy(result); r["candidates"] = []; cases["WHY_PLAN_CANDIDATE_MISSING"] = r
    for code, bad in cases.items():
        with pytest.raises(EvidenceSourceError, match=code):
            explain_plan(bad, version)
    with pytest.raises(EvidenceSourceError, match="WHY_PLAN_STALE_ONTOLOGY_VERSION"):
        explain_plan(result, "sha256:other")
    with pytest.raises(EvidenceSourceError, match="WHY_PLAN_PLAN_NOT_EXPLAINED"):
        explain_plan(result, version, plan_id="no-such-plan")


def test_router_why_plan_reads_run_from_store(run, tmp_path, engine, service, student):
    from backend.app.services.agent_run_store import AgentRunStore
    result, version = run
    store = AgentRunStore(tmp_path / "runs")
    store.save_result(result)
    router = QAToolRouter(engine, service, run_store=store)
    router.version = version                                  # ontology của run mẫu
    ctx = QAContext(last_run_id=result["run_id"])
    resp = router.answer(student, "Vì sao Agent đề xuất kế hoạch này?", ctx)
    assert resp.outcomes[0].status == "ok" and resp.outcomes[0].result.plan_id == "RUN_why-plan-1"
    assert router.answer(student, "Vì sao Agent đề xuất kế hoạch này?", QAContext(last_run_id="RUN_missing")).outcomes[0].status == "needs_plan"
