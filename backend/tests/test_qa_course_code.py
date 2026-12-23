"""Hỏi mã học phần thì chỉ trả mã; ghi sẵn mã trong câu thì là hỏi thông tin của học phần đó."""
import json

import pytest

from backend.app.config import Config
from backend.app.models.student import StudentProfile
from backend.app.qa import QAContext, QAToolRouter
from backend.app.qa import understanding as U
from backend.app.qa.answer import compose
from backend.app.services.ontology_evidence_service import OntologyEvidenceService
from backend.app.services.recommendation_engine import RecommendationEngine


@pytest.fixture(scope="module")
def engine():
    return RecommendationEngine(Config.ONTOLOGY_PATH)


@pytest.fixture(scope="module")
def router(engine):
    return QAToolRouter(engine, OntologyEvidenceService(Config.ONTOLOGY_PATH, graph=engine.graph))


@pytest.fixture()
def ask(engine, router):
    names, context = {c: d.get("name") for c, d in engine.course_data.items()}, QAContext()
    student = StudentProfile(student_id="QA_M", name="t", year_admitted=2023, major="Công nghệ thông tin",
                             specialization="Công nghệ phần mềm", current_semester=3, academic_class="65_TTMMT")
    return lambda q: compose(router.answer(student, q, context), names, engine.course_data)


@pytest.mark.parametrize("question, code", [
    ("bạn cho tôi biết thông tin về mã học phần triết hcj", "POL307"),      # câu người dùng báo (gõ sai chính tả)
    ("mã học phần triết học là gì", "POL307"), ("mã môn Kỹ thuật lập trình", "SOT320"),
    ("Kỹ thuật lập trình mã gì", "SOT320"), ("Kỹ thuật lập trình có mã số là bao nhiêu?", "SOT320"),
])
def test_code_question_returns_only_the_code(ask, question, code):
    answer = ask(question)
    assert answer.verified and answer.text.startswith(f"Mã học phần: {code} – ") and "\n" not in answer.text
    assert answer.evidence


@pytest.mark.parametrize("follow", ["tôi chỉ hỏi cái mã", "mã môn đó là gì", "mã là gì", "cho tôi mã học phần"])
def test_code_follow_up_uses_previous_course(ask, follow):
    ask("Kỹ thuật lập trình có mấy tín chỉ?")
    assert ask(follow).text.startswith("Mã học phần: SOT320 – ")


def test_code_question_without_course_asks_then_accepts_a_name(ask):
    assert "học phần nào" in ask("cho tôi mã học phần").text
    assert ask("Kỹ thuật lập trình").text.startswith("Mã học phần: SOT320 – ")


def test_code_with_another_field_answers_both(ask):
    text = ask("mã và số tín chỉ của Kỹ thuật lập trình").text
    assert "SOT320" in text and "3 tín chỉ" in text and "Chuẩn đầu ra" not in text


@pytest.mark.parametrize("question", ["cho tôi thông tin mã học phần SOT320", "mã học phần SOT320", "mã SOT320 là môn gì"])
def test_question_that_gives_a_code_returns_full_info(ask, question):
    assert "Chuẩn đầu ra" in ask(question).text


def test_unknown_code_is_still_reported_absent(ask):
    ask("Kỹ thuật lập trình có mấy tín chỉ?")
    assert "Không có học phần “ipzz”" in ask("mã học phần ipzz á").text


def test_llm_cannot_widen_a_code_question(engine):
    reply = json.dumps({"intents": [{"intent": U.COURSE_INFO, "course_mentions": ["kỹ thuật lập trình"], "fields": []}]})
    parser = U.LLMParser(U.EntityLinker(engine.course_data), lambda _prompt: reply)
    assert parser.parse("mã của kỹ thuật lập trình").primary.fields == U.CODE_ONLY


@pytest.mark.parametrize("question", ["Kỹ thuật lập trình mà toang thì sao", "mã ngành công nghệ thông tin là gì",
                                      "mã sinh viên của tôi là gì"])
def test_other_uses_of_the_word_are_not_code_questions(engine, question):
    parsed = U.RuleBasedParser(U.EntityLinker(engine.course_data)).parse(question, QAContext(last_codes=("SOT320",)))
    assert parsed.primary.fields != U.CODE_ONLY


def test_dot_inside_a_course_name_does_not_split_the_question():
    from backend.app.app import app
    from backend.app.qa.understanding import EntityLinker, RuleBasedParser
    item = RuleBasedParser(EntityLinker(app.recommendation_engine.course_data)).parse("Mã học phần Tiếng Anh B1.2 là gì?").primary
    assert item.course_codes == ("FLS315",) and item.fields == ("name",)


def test_courses_not_passed_yet_means_failed_courses():
    from backend.app.app import app
    from backend.app.qa.understanding import EntityLinker, RuleBasedParser
    parser = RuleBasedParser(EntityLinker(app.recommendation_engine.course_data))
    assert parser.parse("Liệt kê các môn tôi chưa đạt.").primary.intent == "FAILED_COURSES"
    assert parser.parse("Còn những môn bắt buộc nào chưa học?").primary.intent == "GRAD_GAP"
