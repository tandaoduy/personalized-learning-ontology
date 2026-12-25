"""Bộ chấm của experiments/run_qa_benchmark.py: thuần hàm, không cần ontology."""
from experiments.run_qa_benchmark import behaviour, codes_in, prf, score, should_skip, summarize

KNOWN = {"SOT315", "SOT320", "INS326", "85097", "851111"}


def rec(**kw):
    base = {"primary_intent": "IMPACT", "question": "Rớt SOT315 thì sao?", "entities": ["SOT315"], "gold": {}, "category": "standard",
            "should_refuse": False, "requires_run": False, "split": "dev", "id": "Q"}
    return {**base, **kw}


def run(text, statuses=("ok",), **kw):
    return {"answer": text, "part_statuses": list(statuses), "refused": False, **kw}


def test_codes_and_prf():
    assert codes_in("SOT315, sot320 và 85097; năm 2023") == {"SOT315", "SOT320", "85097"}
    s = prf({"A", "B"}, {"B", "C"})
    assert (s["precision"], s["recall"], s["extra"], s["missing"]) == (0.5, 0.5, ["A"], ["C"])


def test_impact_excludes_asked_course_and_flags_extra():
    r = rec(gold={"all": ["SOT320", "INS326"]})
    assert score(r, run("Ảnh hưởng: SOT320, INS326 (SOT315 là môn bạn hỏi)"), KNOWN)["correct"] is True
    bad = score(r, run("Ảnh hưởng: SOT320"), KNOWN)
    assert bad["correct"] is False and bad["detail"]["missing"] == ["INS326"]


def test_hallucination_ignores_codes_typed_by_user():
    r = rec(question="Môn ZZZ777 mấy tín chỉ?", gold={"type": "refuse", "reason": "unknown"})
    assert score(r, run("Không có học phần ZZZ777", ("needs_clarification",)), KNOWN)["hallucinated_codes"] == []
    assert score(r, run("ABC123 có 3 tín chỉ"), KNOWN)["hallucinated_codes"] == ["ABC123"]


def test_refusal_and_clarify_behaviour():
    r = rec(gold={"type": "refuse"})
    assert score(r, run("Xin lỗi", ("unsupported",)), KNOWN)["correct"] is True
    assert score(r, run("SOT315 có 3 tín chỉ"), KNOWN)["correct"] is False
    assert behaviour(run("Bạn hỏi môn nào?", ("needs_clarification",))) == "clarify"
    assert behaviour({"answer": "Xin lỗi, mình không biết", "part_statuses": []}) == "refuse"   # B1: đoán theo từ khóa


def test_accelerate_uses_structured_candidates_not_text():
    gold = {"pool_upper_bound": ["SOT320"], "due_now_or_earlier": ["SOT315"]}
    r = rec(primary_intent="ACCELERATE", gold=gold)
    ok = run("Kế hoạch đúng tiến độ gồm SOT315; học vượt SOT320", structured={"candidates": ["SOT320"]})
    assert score(r, ok, KNOWN)["correct"] is True
    assert score(r, run("học vượt SOT315", structured={"candidates": ["SOT315"]}), KNOWN)["correct"] is False
    assert score(r, run("chưa có môn nào", structured={"candidates": []}), KNOWN)["correct"] is True


def test_skip_and_summary():
    assert should_skip(rec(role="advisor")) == "advisor"
    assert should_skip(rec(requires_run=True)) == "needs_agent_run"
    assert should_skip(rec()) is None
    rows = [{"primary_intent": "IMPACT", "latency_ms": 10.0, "score": {"correct": True, "hallucinated_codes": [], "f1": 1.0}, "evidence_coverage": 1.0},
            {"primary_intent": "IMPACT", "skipped": "advisor"}]
    assert "| IMPACT | 1 | 1 | 1/1 | 1.000 | 0/1 | 1.00 |" in summarize(rows)
