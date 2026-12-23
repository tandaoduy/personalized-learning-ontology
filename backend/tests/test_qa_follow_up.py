"""Hỏi nối tiếp: câu sau không nêu tên môn (hoặc không nêu lại ý hỏi) phải hiểu theo lượt trước, nhưng không được trả lời
nhầm bằng môn cũ khi sinh viên nhắc tới một môn không nhận ra."""
import json

import pytest

from backend.app.config import Config
from backend.app.models.student import StudentProfile
from backend.app.qa import QAContext, QAToolRouter
from backend.app.qa import understanding as U
from backend.app.services.ontology_evidence_service import OntologyEvidenceService
from backend.app.services.recommendation_engine import RecommendationEngine

KTLT, MMT = "SOT320", "Mạng máy tính"


@pytest.fixture(scope="module")
def engine():
    return RecommendationEngine(Config.ONTOLOGY_PATH)


@pytest.fixture(scope="module")
def service(engine):
    return OntologyEvidenceService(Config.ONTOLOGY_PATH, graph=engine.graph)


@pytest.fixture(scope="module")
def student():
    return StudentProfile(student_id="QA_F", name="t", year_admitted=2023, major="Công nghệ thông tin",
                          specialization="Công nghệ phần mềm", current_semester=3, academic_class="65_TTMMT")


@pytest.fixture()
def chat(engine, service, student):
    router, context = QAToolRouter(engine, service), QAContext()

    def ask(question):
        response = router.answer(student, question, context)
        return response.parsed.primary, response.outcomes[0]
    ask.context = context
    return ask


@pytest.mark.parametrize("question, intent, fields", [
    ("cho tooi chuẩn đầu ra", U.COURSE_INFO, ("outcomes",)),              # đúng câu người dùng báo lỗi (gõ telex sót)
    ("Chuẩn đầu ra là gì?", U.COURSE_INFO, ("outcomes",)),
    ("vậy có mấy tín chỉ", U.COURSE_INFO, ("credits",)),
    ("cần điều kiện tiên quyết gì không", U.COURSE_INFO, ("prerequisites",)),
    ("cho em xin mô tả của nó với ạ", U.COURSE_INFO, ("description",)),
    ("nếu rớt thì ảnh hưởng gì?", U.IMPACT, ()),
    ("có môn nào thay thế được không?", U.SUBSTITUTE, ()),
])
def test_question_without_course_uses_previous_course(chat, question, intent, fields):
    chat("Kỹ thuật lập trình có bao nhiêu tín chỉ?")
    parsed, outcome = chat(question)
    assert (parsed.intent, parsed.course_codes, parsed.fields) == (intent, (KTLT,), fields)
    assert outcome.status == "ok"


def test_chain_of_follow_ups_keeps_the_course_and_new_course_replaces_it(chat):
    chat("Kỹ thuật lập trình có bao nhiêu tín chỉ?")
    chat("chuẩn đầu ra là gì")
    assert chat("còn mô tả thì sao")[0].course_codes == (KTLT,)
    new, _ = chat(f"{MMT} có mấy tín chỉ?")
    assert new.course_codes and KTLT not in new.course_codes
    assert chat("tiên quyết là gì")[0].course_codes == new.course_codes


def test_same_question_for_another_course(chat):
    chat("Chuẩn đầu ra của Kỹ thuật lập trình là gì?")
    parsed, outcome = chat(f"còn {MMT} thì sao?")
    assert parsed.intent == U.COURSE_INFO and parsed.fields == ("outcomes",)
    assert parsed.course_codes and KTLT not in parsed.course_codes and outcome.status == "ok"


def test_course_name_answers_the_clarification(chat):
    assert chat("cho tôi chuẩn đầu ra")[1].status == "needs_clarification"
    parsed, outcome = chat("Kỹ thuật lập trình")
    assert (parsed.fields, parsed.course_codes, outcome.status) == (("outcomes",), (KTLT,), "ok")


@pytest.mark.parametrize("question", [
    "Phép thuật hắc ám có mấy tín chỉ?", "Môn XYZ999 có bao nhiêu tín chỉ?", "blockchain có mấy tín chỉ",
    "Học phần tiên quyết của Nghệ thuật pha chế cà phê là gì?", "Nếu rớt QQQ1234 thì ảnh hưởng những môn nào?",
])
def test_unknown_course_is_never_answered_with_the_previous_course(chat, question):
    chat("Kỹ thuật lập trình có bao nhiêu tín chỉ?")
    parsed, outcome = chat(question)
    assert not parsed.course_codes and outcome.status == "needs_clarification"
    # và câu kế tiếp cũng không quay về môn cũ
    assert chat("chuẩn đầu ra là gì")[1].status == "needs_clarification"


@pytest.mark.parametrize("question", ["Môn nào có 3 tín chỉ?", "Những học phần nào không có tiên quyết?",
                                      "Em học được bao nhiêu tín chỉ rồi?"])
def test_general_questions_do_not_use_the_previous_course(chat, question):
    chat("Kỹ thuật lập trình có bao nhiêu tín chỉ?")
    assert KTLT not in chat(question)[0].course_codes


def test_out_of_scope_question_keeps_the_course(chat):
    chat("Kỹ thuật lập trình có bao nhiêu tín chỉ?")
    chat("hôm nay trời đẹp quá")
    assert chat("chuẩn đầu ra là gì")[0].course_codes == (KTLT,)


@pytest.mark.parametrize("question, mentions, expected", [
    ("học xong thì làm được những gì", [], (KTLT,)),
    ("môn blockchain học xong làm được gì", [], ()),                     # LLM bỏ sót tên môn: vẫn không dùng môn cũ
    ("học xong phép thuật thì làm được gì", ["phép thuật"], ()),
])
def test_llm_follow_up_uses_history_only_when_no_course_is_named(engine, question, mentions, expected):
    reply = json.dumps({"intents": [{"intent": U.COURSE_INFO, "course_mentions": mentions, "fields": ["outcomes"]}]})
    parser = U.LLMParser(U.EntityLinker(engine.course_data), lambda _prompt: reply)
    assert parser.parse(question, QAContext(last_codes=(KTLT,))).primary.course_codes == expected


@pytest.mark.parametrize("question, code", [
    ("kỹ thuật lập trình là gì", KTLT), ("môn kỹ thuật lập trình là gì vậy", KTLT), ("Kỹ thuật lập trình là môn gì?", KTLT),
    ("lịch sử đảng là gì", "POL310"), ("giới thiệu môn Kỹ thuật lập trình", KTLT), ("CSDL là gì", "INS330"),
])
def test_overview_question_always_covers_every_field(engine, question, code):
    def no_llm(_prompt):
        raise AssertionError("câu hỏi chung không được để LLM chọn mục trả lời")
    parsed = U.HybridParser(U.EntityLinker(engine.course_data), no_llm).parse(question).primary
    assert (parsed.intent, parsed.course_codes, parsed.fields) == (U.COURSE_INFO, (code,), U.INFO_FIELDS)


def test_overview_of_previous_course_and_specific_question_stay_distinct(chat):
    chat("Kỹ thuật lập trình có bao nhiêu tín chỉ?")
    assert chat("môn đó là gì")[0].fields == U.INFO_FIELDS
    assert chat("chuẩn đầu ra của môn đó là gì")[0].fields == ("outcomes",)


def test_llm_cannot_narrow_an_overview_question(engine):
    reply = json.dumps({"intents": [{"intent": U.COURSE_INFO, "course_mentions": ["kỹ thuật lập trình"], "fields": ["description"]}]})
    parser = U.LLMParser(U.EntityLinker(engine.course_data), lambda _prompt: reply)
    assert parser.parse("kỹ thuật lập trình là gì").primary.fields == U.INFO_FIELDS
