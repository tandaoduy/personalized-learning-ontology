"""Từ ngữ khiếm nhã: nhắc nhẹ, vẫn trả lời câu hỏi thật, không nhận nhầm từ tiếng Việt thường gặp."""
import json
from pathlib import Path

import pytest

from backend.app.app import app
from backend.app.qa.politeness import REMINDERS, REMINDERS_ONLY, check
from backend.app.routes import qa_routes

QUESTIONS = Path(__file__).resolve().parents[2] / "experiments" / "qa_benchmark" / "questions.jsonl"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(qa_routes, "LOG_PATH", tmp_path / "turns.jsonl")
    monkeypatch.setattr(app, "qa_llm_call", None, raising=False)
    app.config.update(TESTING=True)
    c = app.test_client()
    with c.session_transaction() as auth:
        auth["role"], auth["username"] = "student", "SV001"
    c.log = tmp_path / "turns.jsonl"
    return c


def ask(client, question):
    return client.post("/api/qa/ask", json={"question": question}).get_json()["data"]


@pytest.mark.parametrize("text", ["đụ mẹ", "Đụụ  mẹ", "ĐM", "vcl", "đm bot ngu quá", "wtf"])
def test_rude_only(text):
    result = check(text)
    assert result.rude and not result.has_question


@pytest.mark.parametrize("text", [
    "lớn", "các buổi học", "đi học", "ngoại ngữ có mấy tín chỉ", "ngoai ngu la gi", "vl đại cương là gì", "chứng chỉ cc", "du lịch",
    "Độ khó của môn này", "mẹ tôi hỏi môn này mấy tín chỉ",
])
def test_ordinary_words_are_not_flagged(text):
    assert not check(text).rude


def test_no_false_positive_on_courses_and_benchmark_questions():
    names = [d.get("name") or "" for d in app.recommendation_engine.course_data.values()]
    records = [json.loads(line) for line in QUESTIONS.read_text(encoding="utf-8").splitlines() if line.strip()]
    questions = [r["question"] for r in records if not r["category"].startswith("rude_")]
    assert all(check(r["question"]).rude for r in records if r["category"].startswith("rude_"))
    assert [t for t in names + questions if check(t).rude] == []


def test_rude_message_gets_reminder_and_is_not_logged(client):
    data = ask(client, "đụ mẹ")
    assert data["answer"] in REMINDERS_ONLY and data["reminder"]
    assert "đụ" not in client.log.read_text(encoding="utf-8")


def test_rude_question_is_still_answered_and_keeps_history(client):
    ask(client, "Kỹ thuật lập trình có mấy tín chỉ?")
    assert ask(client, "đụ mẹ")["reminder"]                       # nhắc xong vẫn nhớ môn đang hỏi
    data = ask(client, "đm cho tôi chuẩn đầu ra")
    assert data["answer"].startswith(REMINDERS) and "SOT320" in data["answer"] and data["parts"][0]["status"] == "ok"
    assert "đm" not in client.log.read_text(encoding="utf-8")


def test_llm_never_receives_rude_words(client, monkeypatch):
    seen = []

    def llm(prompt):
        seen.append(prompt)
        raise RuntimeError("offline")
    monkeypatch.setattr(qa_routes, "_llm_call", lambda: llm)
    assert ask(client, "đm hôm nay trời đẹp ghê")["answer"] in REMINDERS_ONLY      # ngoài phạm vi: chỉ nhắc
    assert seen and all("đm" not in p.rsplit("\n", 1)[-1] for p in seen)


def test_polite_question_has_no_reminder(client):
    assert "reminder" not in ask(client, "Kỹ thuật lập trình có mấy tín chỉ?")


def test_rude_message_without_login_is_still_rejected():
    app.config.update(TESTING=True)
    assert app.test_client().post("/api/qa/ask", json={"question": "đụ mẹ"}).status_code in (302, 401, 403)


def test_reminders_rotate_and_apologise(client):
    answers = [ask(client, "đụ mẹ")["answer"] for _ in range(len(REMINDERS_ONLY) + 1)]
    assert len(set(REMINDERS_ONLY)) == len(REMINDERS_ONLY) == 20
    assert set(answers) == set(REMINDERS_ONLY) and all(a != b for a, b in zip(answers, answers[1:]))
    assert all(("xin lỗi" in t.lower() or "rất tiếc" in t) and "ví dụ" not in t for t in REMINDERS_ONLY)
