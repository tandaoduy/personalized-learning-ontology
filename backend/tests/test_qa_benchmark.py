"""Bộ câu hỏi kiểm thử chatbot (experiments/qa_benchmark): cấu trúc, độ phủ, tính tất định và đáp án vàng hợp lệ."""
import json
from collections import Counter
from hashlib import sha256
from pathlib import Path

import pytest

from backend.app.config import Config
from experiments.qa_benchmark.build_questions import OUT, Builder

CORE = ("COURSE_INFO", "IMPACT", "GRAD_GAP", "SUBSTITUTE", "ACCELERATE", "WHY_PLAN", "PLAN_REQUEST")


def load(name):
    return [json.loads(line) for line in (OUT / name).read_text(encoding="utf-8").splitlines()]


@pytest.fixture(scope="module")
def builder():
    b = Builder(Path(Config.ONTOLOGY_PATH))
    b.build()
    return b


@pytest.fixture(scope="module")
def in_sync(builder):
    """Bộ câu hỏi gắn với một bản ontology (băm trong MANIFEST). Ontology đổi (vd. Phòng Đào tạo sửa học phần) thì đáp án vàng cũ
    có thể không còn đúng: bỏ qua các kiểm tra phụ thuộc ontology và nhắc chạy lại build_questions + verify_gold."""
    manifest = json.loads((OUT / "MANIFEST.json").read_text(encoding="utf-8"))
    if manifest["ontology_sha256"] != builder.ref.file_sha256:
        pytest.skip("ontology đã đổi so với lúc sinh bộ câu hỏi; chạy: python -m experiments.qa_benchmark.build_questions rồi verify_gold")


@pytest.fixture(scope="module")
def questions():
    return load("questions.jsonl")


@pytest.fixture(scope="module")
def students():
    return {s["ref"]: s for s in load("students.jsonl")}


def test_size_and_per_intent_minimum(questions):
    assert 300 <= len(questions) <= 400
    counts = Counter(q["primary_intent"] for q in questions)
    assert all(counts[i] >= 25 for i in CORE), counts
    assert counts["OUT_OF_SCOPE"] >= 15


def test_ids_unique_fields_and_splits(questions):
    assert len({q["id"] for q in questions}) == len(questions)
    for q in questions:
        assert {"id", "question", "primary_intent", "intents", "category", "gold", "split", "should_refuse", "entities", "student_ref"} <= set(q)
        assert q["intents"][0] == q["primary_intent"] and q["split"] in ("dev", "test") and q["question"].strip()
    for intent in CORE:
        assert {q["split"] for q in questions if q["primary_intent"] == intent} == {"dev", "test"}
    assert not [k for k, n in Counter((q["question"], q["student_ref"], json.dumps(q["history"])) for q in questions).items() if n > 1]


def test_required_difficulty_categories_are_present(questions):
    categories = {q["category"] for q in questions}
    assert {"standard", "natural", "no_diacritics", "typo", "short", "by_code", "ambiguous_name", "missing_entity", "unknown_course",
            "out_of_scope", "context_pronoun", "entity_typo", "compound", "missing_data", "with_student", "abbreviation"} <= categories


def test_every_program_in_ontology_is_covered(in_sync, builder, questions):
    programs = set(builder.ref.programs)
    assert programs and all(sum(1 for q in questions if q["program_id"] == p) >= 10 for p in programs)


def test_students_are_synthetic_and_consistent_with_ontology(in_sync, builder, students, questions):
    assert students and all(s["synthetic"] for s in students.values())
    assert all(s["student_id"].startswith("BM_") for s in students.values() if s.get("roster") != "advisor")
    for s in students.values():
        assert s["program_id"] in builder.ref.programs and set(s["passed_courses"]) <= set(builder.ref.courses)
    assert all(q["student_ref"] in students for q in questions if q["student_ref"])


def test_entities_and_gold_codes_exist_in_ontology(in_sync, builder, questions):
    courses = set(builder.ref.courses)
    for q in questions:
        assert set(q["entities"]) <= courses, q["id"]
        gold = q["gold"]
        for key in ("all", "missing_required", "pool", "pool_upper_bound", "due_now_or_earlier", "candidates"):
            if key == "candidates" and gold.get("reason") == "student_ambiguous":
                continue                                                     # ứng viên là sinh viên, không phải học phần
            if isinstance(gold.get(key), list):
                assert set(gold[key]) <= courses, (q["id"], key)


def test_unknown_course_questions_really_use_nonexistent_courses(in_sync, builder, questions):
    known = {builder.ref.courses[c]["name"].lower() for c in builder.ref.courses} | {c.lower() for c in builder.ref.courses}
    for q in questions:
        if q["category"] == "unknown_course":
            assert q["gold"]["mention"].lower() not in known and q["should_refuse"]


def test_refusal_and_clarification_flags_match_gold(questions):
    for q in questions:
        kind = q["gold"].get("type")
        assert q["should_refuse"] == (kind == "refuse"), q["id"]
        if kind == "clarify":
            assert q["gold"]["reason"] in ("course_ambiguous", "course_missing", "student_ambiguous", "student_missing")
            if q["gold"]["reason"] == "course_ambiguous":
                assert len(q["gold"]["candidates"]) >= 2


def test_abbreviation_questions_resolve_or_ask(in_sync, builder, questions):
    abbr = [q for q in questions if q["category"] == "abbreviation"]
    assert len(abbr) >= 10
    assert any(q["entities"] for q in abbr) and any(q["gold"].get("type") == "clarify" for q in abbr)
    for q in abbr:
        assert q["mentions"] and q["mentions"][0] in q["question"]
        assert bool(q["entities"]) != (q["gold"].get("type") == "clarify"), q["id"]


def test_advisor_questions_cover_scope_failures_and_batches(students, questions):
    adv = [q for q in questions if q.get("role") == "advisor"]
    assert len(adv) >= 35 and {q["split"] for q in adv} == {"dev", "test"}
    assert {"advisor_id", "advisor_name", "advisor_plain", "advisor_given", "advisor_many", "advisor_class", "advisor_context",
            "advisor_out_of_scope", "advisor_ambiguous", "advisor_missing", "advisor_compound"} <= {q["category"] for q in adv}
    roster = {r: s for r, s in students.items() if s.get("roster") == "advisor"}
    classes = {s["academic_class"] for s in roster.values()}
    assert len(classes) == 2                                                 # một lớp được phân công, một lớp không
    for q in adv:
        scope = set(q["advisor_classes"])
        assert len(scope) == 1 and scope < classes
        assert all(roster[r]["academic_class"] in scope for r in q["student_refs"]), q["id"]   # đáp án chỉ về lớp được phân công
        if q["category"] == "advisor_out_of_scope":
            assert q["should_refuse"] and not q["student_refs"]
            outside = [s for s in roster.values() if s["academic_class"] not in scope]
            assert not any(s["name"] in q["question"] for s in roster.values() if s["academic_class"] in scope)
            assert any(s["name"] in q["question"] or f"SV{s['student_id']}" in q["question"] for s in outside) or "rớt" in q["question"]
    failed = [q for q in adv if q["gold"].get("type") == "failed"]
    assert any(f["owed"] for q in failed for f in q["gold"]["students"].values())
    assert any(f["recovered"] for q in failed for f in q["gold"]["students"].values())
    assert any(not f["owed"] for q in failed for f in q["gold"]["students"].values())          # có cả sinh viên không nợ môn


def test_gold_is_informative_not_trivial(questions):
    impact = [q for q in questions if q["primary_intent"] == "IMPACT" and "empty" in q["gold"]]
    assert sum(q["gold"]["empty"] for q in impact) <= len(impact) * 0.25
    assert any(q["gold"]["status"] == "required_not_substitutable" for q in questions if q["primary_intent"] == "SUBSTITUTE" and "status" in q["gold"])
    assert any(q["category"] == "missing_data" for q in questions)         # có câu hỏi về dữ liệu đề cương còn trống


def test_generation_is_deterministic_and_matches_committed_files(in_sync, builder, questions):
    assert [json.loads(json.dumps(r, ensure_ascii=False)) for r in builder.records] == questions
    manifest = json.loads((OUT / "MANIFEST.json").read_text(encoding="utf-8"))
    assert manifest["questions_sha256"] == sha256((OUT / "questions.jsonl").read_bytes()).hexdigest()
    assert manifest["students_sha256"] == sha256((OUT / "students.jsonl").read_bytes()).hexdigest()
