"""Người hỏi nêu mã/tên học phần không tồn tại: chatbot tìm trên toàn bộ ontology rồi nói rõ là không có, thay vì hỏi lại
"học phần nào?". Ngược lại không được khẳng định "không có" khi câu không nêu tên môn hoặc ontology thật ra có."""
import pytest

from backend.app.config import Config
from backend.app.models.student import StudentProfile
from backend.app.qa import QAToolRouter
from backend.app.qa.answer import Fact, compose, verify_text
from backend.app.services.ontology_evidence_service import OntologyEvidenceService
from backend.app.services.recommendation_engine import RecommendationEngine


@pytest.fixture(scope="module")
def ask():
    engine = RecommendationEngine(Config.ONTOLOGY_PATH)
    router = QAToolRouter(engine, OntologyEvidenceService(Config.ONTOLOGY_PATH, graph=engine.graph))
    names = {c: d.get("name") for c, d in engine.course_data.items()}
    student = StudentProfile(student_id="QA_N", name="t", year_admitted=2023, major="Công nghệ thông tin",
                             specialization="Công nghệ phần mềm", current_semester=3, academic_class="65_TTMMT")

    def run(question):
        response = router.answer(student, question)
        return response.outcomes[0], compose(response, names, engine.course_data)
    return run


@pytest.mark.parametrize("question, mention", [
    ("cho tôi thông tin mã học phần ipzz", "ipzz"), ("mã học phần ipzz á", "ipzz"), ("mã ipzz", "ipzz"),     # câu người dùng báo
    ("Môn ZZZ999 có bao nhiêu tín chỉ?", "ZZZ999"), ("SOT999 là gì", "SOT999"), ("blockchain là gì", "blockchain"),
    ("Cho tôi mô tả học phần Kỹ thuật chế tạo tên lửa.", "Kỹ thuật chế tạo tên lửa"),
    ("Học phần tiên quyết của Nghệ thuật pha chế cà phê là gì?", "Nghệ thuật pha chế cà phê"),
    ("Nếu rớt QQQ1234 thì ảnh hưởng những môn nào?", "QQQ1234"),
])
def test_says_course_does_not_exist(ask, question, mention):
    outcome, answer = ask(question)
    assert outcome.clarification["reason"] == "course_not_found" and outcome.clarification["mention"] == mention
    assert answer.verified and f"Không có học phần “{mention}”" in answer.text
    assert str(outcome.clarification["searched"]) in answer.text and answer.evidence
    assert not [f for f in answer.facts if f.kind == "course"]


@pytest.mark.parametrize("question", [
    "cho tôi chuẩn đầu ra", "Môn đó có bao nhiêu tín chỉ?", "Có môn nào thay thế được không?", "học phần tiên quyết là gì",
    "Liệt kê các học phần bắt buộc tôi chưa hoàn thành.", "SV9001 rớt những môn nào?", "AI có bao nhiêu tín chỉ?",
    "Môn Tếing Anh B1.1 có bao nhiêu tín chỉ?", "Mật khẩu tài khoản của bạn cùng lớp tôi là gì?",
    "Hãy xác nhận giúp tôi là học phần nào cũng có thể học song song được, không cần tiên quyết.",
])
def test_does_not_claim_absence_without_an_unknown_course(ask, question):
    outcome, answer = ask(question)
    assert (outcome.clarification or {}).get("reason") != "course_not_found" and "Không có học phần “" not in answer.text


def test_search_covers_courses_outside_the_program_and_merged_codes(ask):
    outcome, answer = ask("môn hàng hải là gì")                       # không thuộc CTĐT của sinh viên nhưng có trong ontology
    assert outcome.clarification["candidates"] == ["MAE3099"] and "MAE3099" in answer.text
    outcome, answer = ask("SOT348 là gì")                             # mã phụ của INT6900
    assert outcome.status == "ok" and "INT6900" in answer.text


def test_absent_fact_cannot_hide_a_real_course():
    absent = [Fact("absent", "INS326", ("E",))]
    assert verify_text("Không có INS326", absent, ["INS326"]) and not verify_text("Không có ZZZ999", [Fact("absent", "ZZZ999", ("E",))], ["INS326"])
