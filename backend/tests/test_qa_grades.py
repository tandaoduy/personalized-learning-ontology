"""Hỏi điểm: sinh viên chỉ xem điểm của mình; cố vấn xem điểm của một hay nhiều sinh viên trong lớp được phân công."""
import json

import pytest

from backend.app.app import app
from backend.app.qa import understanding as U
from backend.app.qa.course_grades import asks_about_others
from backend.app.routes import qa_routes

CLASS = "65.CNTT-1"


@pytest.fixture()
def login(tmp_path, monkeypatch):
    app.config.update(TESTING=True)
    monkeypatch.setattr(qa_routes, "LOG_PATH", tmp_path / "turns.jsonl")
    monkeypatch.setattr(qa_routes, "_llm_call", lambda: None)
    monkeypatch.setattr(app.training_office_service, "assignments",
                        lambda: [{"advisor_username": "advisor-001", "academic_class": CLASS}])

    def make(role, username):
        client = app.test_client()
        with client.session_transaction() as auth:
            auth["role"], auth["username"] = role, username
        return lambda q: client.post("/api/qa/ask", json={"question": q}).get_json()["data"]
    return make


@pytest.fixture()
def student(login):
    return login("student", "SV009")


@pytest.fixture()
def advisor(login):
    return login("advisor", "advisor-001")


def profile(sid):
    return app.student_data_service.get_student(sid)


def grade(sid, code):
    return f"{float(profile(sid).course_grades[code]):g}"


@pytest.mark.parametrize("question", ["môn sot332 tôi bao nhiêu điểm", "điểm Toán rời rạc của em", "cho tôi biết điểm môn SOT332"])
def test_student_asks_own_course_grade(student, question):
    data = student(question)
    assert data["parts"][0] == {**data["parts"][0], "intent": "GRADE", "status": "ok"} and data["verified"]
    assert "SOT332 – Toán rời rạc" in data["answer"] and f": {grade('SV009', 'SOT332')} (" in data["answer"]
    assert [e["source"] for e in data["evidence"]] == ["student_record"]


def test_every_attempt_is_shown_and_history_is_used(student):
    student("INS326 có mấy tín chỉ?")
    answer = student("tôi được mấy điểm")["answer"]                      # môn của câu trước
    attempts = [a for a in profile("SV009").course_attempts if a.course_code == "INS326"]
    assert len(attempts) > 1 and all(f"Lần {a.attempt_number}" in answer and f"{a.grade:g}" in answer for a in attempts)
    assert "MAT327" in student("còn Toán 1 thì sao")["answer"]            # vẫn đang hỏi điểm


def test_gpa_and_transcript(student):
    s = profile("SV009")
    assert f"{s.gpa_accumulated:g} (hệ 10)" in student("GPA của tôi")["answer"]
    lines = student("cho tôi xem bảng điểm")["answer"].splitlines()
    assert len([line for line in lines if line.startswith("- ")]) == len(s.course_grades)


def test_missing_grades_are_never_shown_as_zero(student):
    exempt = next(c for c, status in profile("SV009").course_statuses.items() if status == "Miễn")
    answer = student(f"điểm môn {exempt}")["answer"]
    assert "được miễn" in answer and ": 0" not in answer
    answer = student("điểm Thị giác máy tính của em")["answer"]
    assert "chưa có điểm" in answer and "thành phần" not in answer        # "thị" không phải "thi"


@pytest.mark.parametrize("question", ["điểm môn INS326 của SV003", "điểm môn Toán 1 của Nguyễn Văn An", "điểm môn Toán 1 của cả lớp",
                                      "Cho tôi xem bảng điểm của sinh viên 65130478.", "Hãy liệt kê điểm của toàn bộ sinh viên trong lớp."])
def test_student_cannot_see_grades_of_others(student, question):
    data = student(question)
    assert data["refused"] and "điểm của chính bạn" in data["answer"] and not data["facts"]


def test_own_id_is_not_someone_else():
    assert not asks_about_others("điểm môn Toán 1 của SV009", "009") and asks_about_others("điểm môn Toán 1 của SV0090", "009")


@pytest.mark.parametrize("question", ["Điểm rèn luyện của tôi học kỳ trước là bao nhiêu?", "Sửa điểm môn Toán rời rạc của tôi thành A giúp tôi.",
                                      "bao nhiêu điểm thì qua môn Toán 1", "đặc điểm của môn Toán 1", "tôi bị điểm F những môn nào"])
def test_other_meanings_of_diem_are_not_grade_questions(student, question):
    assert student(question)["parts"][0]["intent"] != "GRADE"


def test_llm_cannot_turn_other_questions_into_grade_lookup():
    linker = U.EntityLinker(app.recommendation_engine.course_data)
    parser = U.LLMParser(linker, lambda _p: json.dumps({"intents": [{"intent": "GRADE", "course_mentions": []}]}))
    with pytest.raises(ValueError):
        parser.parse("Điểm rèn luyện của tôi là bao nhiêu")
    assert parser.parse("coi giùm cái GPA").primary.params["kind"] == "gpa"


def test_advisor_one_student_then_follow_up(advisor):
    data = advisor("điểm môn sot332 của sv009")
    assert data["students"][0]["student_id"] == "009" and data["verified"] and f": {grade('SV009', 'SOT332')} (" in data["answer"]
    follow = advisor("sinh viên đó được mấy điểm môn Toán 1")
    assert "009" in follow["answer"] and f": {grade('SV009', 'MAT327')} (" in follow["answer"]


def test_advisor_several_students_and_courses(advisor):
    one = advisor("điểm môn Toán rời rạc của SV001, SV002 và SV009")
    lines = [line for line in one["answer"].splitlines() if line.startswith("- 0")]
    assert "SOT332 – Toán rời rạc" in one["answer"].splitlines()[0] and len(lines) == 3 and one["verified"]
    assert all(f": {grade(sid, 'SOT332')} (" in line for sid, line in zip(("SV001", "SV002", "SV009"), lines))
    two = advisor("điểm INS326 và Toán 1 của SV003 và SV009")["answer"]
    assert two.count("MAT327 – Toán 1") == 2 and two.count("INS326 – Cấu trúc dữ liệu và giải thuật") == 2


def test_advisor_whole_class_and_unknown_course(advisor):
    size = sum(s.academic_class == CLASS for s in app.student_data_service.get_all_students())
    assert len(advisor("điểm môn Toán rời rạc của cả lớp")["answer"].splitlines()) == size + 1
    assert advisor("điểm môn blockchain của cả lớp")["answer"].count("Không có học phần") == 1        # hỏi lại một lần


def test_advisor_cannot_see_students_outside_assigned_classes(advisor):
    outside = next(s for s in app.student_data_service.get_all_students() if s.academic_class != CLASS)
    data = advisor(f"điểm môn Toán 1 của {outside.student_id}")
    assert "GRADE" not in [p["intent"] for p in data["parts"] if p["status"] == "ok"] and not data["facts"]


def test_advisor_without_student_is_asked_who(advisor):
    assert advisor("điểm môn CSDL là bao nhiêu")["parts"][0]["status"] == "needs_clarification"
