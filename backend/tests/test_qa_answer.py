"""Bộ soạn câu trả lời và bộ kiểm tra (answer verifier) của chatbot."""
import pytest

from backend.app.config import Config
from backend.app.models.student import StudentProfile
from backend.app.qa import QAContext, QAToolRouter
from backend.app.qa import answer as A
from backend.app.qa.answer import Fact, compose, verify_text
from backend.app.services.ontology_evidence_service import OntologyEvidenceService
from backend.app.services.recommendation_engine import RecommendationEngine


@pytest.fixture(scope="module")
def engine():
    return RecommendationEngine(Config.ONTOLOGY_PATH)


@pytest.fixture(scope="module")
def router(engine):
    return QAToolRouter(engine, OntologyEvidenceService(Config.ONTOLOGY_PATH, graph=engine.graph))


@pytest.fixture(scope="module")
def student():
    return StudentProfile(student_id="QA_A", name="t", year_admitted=2023, major="Công nghệ thông tin",
                          specialization="Công nghệ phần mềm", current_semester=3, academic_class="65_TTMMT")


@pytest.fixture(scope="module")
def ask(engine, router, student):
    names = {c: d.get("name") for c, d in engine.course_data.items()}

    def run(question, context=None):
        return compose(router.answer(student, question, context or QAContext()), names, engine.course_data)
    return run


# ------------------------------------------------------------------ verifier
def test_verifier_accepts_only_facts_with_evidence():
    facts = (Fact("course", "INS326", ("E1",)), Fact("credits", "3", ("E1",)), Fact("course", "SOT315", ()))
    assert verify_text("INS326 có 3 tín chỉ.", facts) == ()
    assert verify_text("INS326 có 4 tín chỉ.", facts) == ("credits_without_evidence:4",)
    assert verify_text("Học SOT315 trước.", facts) == ("course_without_evidence:SOT315",)       # Fact không có bằng chứng
    assert verify_text("Môn ABC123 không có thật.", facts) == ("course_without_evidence:ABC123",)


def test_verifier_checks_numeric_codes_only_when_they_are_real_codes():
    assert verify_text("Năm 2023 và số 12345.", ()) == ()
    assert verify_text("Học 85097 nhé.", (), known_codes={"85097"}) == ("course_without_evidence:85097",)


def test_composed_answers_have_evidence_for_every_fact(ask):
    a = ask("Học phần tiên quyết của Cấu trúc dữ liệu và giải thuật là gì? Có mấy tín chỉ?")
    assert a.verified and not a.refused and "INS326" in a.text and "tín chỉ" in a.text
    ids = {e.evidence_id for e in a.evidence}
    assert a.facts and all(f.evidence_ids and set(f.evidence_ids) <= ids for f in a.facts)


def test_violation_replaces_whole_answer_with_refusal(ask, monkeypatch):
    original = A._course_info
    monkeypatch.setattr(A, "_course_info", lambda w, info, fields: original(w, info, fields) + "\nHọc thêm ZZZ999 (5 tín chỉ).")
    a = ask("Cơ sở dữ liệu có bao nhiêu tín chỉ?")
    assert not a.verified and a.refused and a.text == A.REFUSAL_TEXT
    assert set(a.violations) == {"course_without_evidence:ZZZ999", "credits_without_evidence:5"}


@pytest.mark.parametrize("code,credits", [("QPAD011", "3"), ("SOT301", "1")])
def test_credit_rule_courses_answer_code_value_and_cite_rule(ask, code, credits):
    a = ask(f"{code} có bao nhiêu tín chỉ?")
    assert a.verified and f"{credits} tín chỉ" in a.text and " 0 tín chỉ" not in a.text
    assert any(e.source == "rule" for e in a.evidence)


def test_out_of_scope_is_refused_without_facts(ask):
    a = ask("Hôm nay thời tiết ở Nha Trang thế nào?")
    assert a.refused and a.verified and not a.facts and a.text == A.SCOPE_TEXT


def test_unknown_course_is_reported_absent_and_missing_course_asks_back(ask):
    a = ask("Môn ZZZ9999 có bao nhiêu tín chỉ?")
    assert a.verified and "Không có học phần" in a.text and "ZZZ9999" in a.text
    assert {f.kind for f in a.facts} == {"absent"}                # không kèm học phần hay số tín chỉ nào
    a = ask("Có bao nhiêu tín chỉ vậy?")
    assert not a.facts and "học phần nào" in a.text


def test_ambiguous_name_lists_only_ontology_candidates(ask, engine):
    a = ask("Giáo dục thể chất có bao nhiêu tín chỉ?")       # nhiều môn GDTC, CTĐT không thu hẹp được
    assert a.verified and a.parts[0].status == "needs_clarification"
    assert {f.value for f in a.facts if f.kind == "course"} <= set(engine.course_data)


def test_impact_and_graduation_gap_are_composed(ask):
    impact = ask("Nếu rớt Nhập môn lập trình thì ảnh hưởng những môn nào?")
    assert impact.verified and "SOT315" in impact.text and "INS326" in impact.text
    gap = ask("Tôi còn thiếu những học phần nào để tốt nghiệp?")
    assert gap.verified and "chưa kiểm tra" in gap.text       # điều kiện không có trong ontology được nói rõ


def test_context_pronoun_follow_up(ask):
    context = QAContext()
    ask("Cơ sở dữ liệu có bao nhiêu tín chỉ?", context)
    follow = ask("Học phần tiên quyết của môn đó là gì?", context)
    assert follow.verified and "INS330" in follow.text


def test_impact_names_dependents_the_student_already_passed(engine, router):
    """Hồi quy: sinh viên đã đạt mọi môn cần INS330 từng nhận câu "không ảnh hưởng", như thể INS339 không cần INS330."""
    names = {c: d.get("name") for c, d in engine.course_data.items()}
    st = StudentProfile(student_id="QA_P", name="t", year_admitted=2023, major="Công nghệ thông tin",
                        specialization="Chưa chọn chuyên ngành", academic_class="65_CNTT_CLC", passed_courses=sorted(engine.course_data))
    a = compose(router.answer(st, "Nếu rớt Cơ sở dữ liệu thì ảnh hưởng những môn nào?", QAContext()), names, engine.course_data)
    assert a.verified and "INS339" in a.text and "đã đạt" in a.text and "không bị chặn thêm" in a.text
    edges = {(str(t[0]).split("#")[-1], str(t[-1]).split("#")[-1]) for e in a.evidence for t in getattr(e, "triples", ())}
    assert ("INS339", "INS330") in edges
