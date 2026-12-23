"""API /api/qa/ask: phân quyền, câu trả lời có bằng chứng, hội thoại nhiều lượt, lập kế hoạch rồi hỏi "vì sao"."""
import json

import pytest

from backend.app.app import app
from backend.app.routes import qa_routes
from backend.app.services.agent_run_store import AgentRunStore

pytestmark = pytest.mark.integration


@pytest.fixture
def make_client(tmp_path, monkeypatch):
    app.config.update(TESTING=True)
    app.agent_run_store = AgentRunStore(tmp_path / "agent-runs")
    monkeypatch.setattr(qa_routes, "LOG_PATH", tmp_path / "qa_logs" / "turns.jsonl")
    app.qa_llm_call = None                      # chỉ dùng bộ luật trong test (không gọi mạng)

    def make(role="student", username="SV001"):
        client = app.test_client()
        with client.session_transaction() as auth:
            auth["role"] = role
            auth["username"] = username
        return client
    return make


def ask(client, question, **extra):
    return client.post("/api/qa/ask", json={"question": question, **extra})


def test_student_gets_verified_answer_with_evidence_and_log(make_client, tmp_path):
    response = ask(make_client(), "Muốn học Cấu trúc dữ liệu và giải thuật cần hoàn thành những học phần nào?")
    assert response.status_code == 200
    data = response.get_json()["data"]
    assert data["verified"] and not data["refused"] and "INS326" in data["answer"]
    assert data["evidence"] and data["ontology_version"].startswith("sha256:") and data["latency_ms"] >= 0
    row = json.loads((tmp_path / "qa_logs" / "turns.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert row["student"] != "SV001" and row["verified"] and row["evidence_ids"]          # mã sinh viên được băm


def test_input_validation_and_roles(make_client):
    student = make_client()
    assert ask(student, "  ").status_code == 400
    assert ask(student, "x" * 501).status_code == 400
    assert ask(make_client("advisor", "advisor-001"), "Em còn thiếu gì để tốt nghiệp?").status_code == 400   # thiếu student_id
    assert ask(make_client("training_office", "pdt"), "Em còn thiếu gì để tốt nghiệp?").status_code == 403
    assert make_client(None, None).post("/api/qa/ask", json={"question": "a"}).status_code == 401


def test_student_cannot_ask_about_another_student(make_client, monkeypatch):
    seen = []
    original = app.student_data_service.get_student
    monkeypatch.setattr(app.student_data_service, "get_student", lambda sid: seen.append(sid) or original(sid))
    ask(make_client(), "Em còn thiếu gì để tốt nghiệp?", student_id="SV999")
    assert seen == ["SV001"]                                    # student_id trong body bị bỏ qua với sinh viên


def test_out_of_scope_is_refused(make_client):
    data = ask(make_client(), "Viết giúp tôi một đoạn code Python sắp xếp mảng.").get_json()["data"]
    assert data["refused"] and not data["facts"]


def test_multi_turn_context_and_reset(make_client):
    client = make_client()
    ask(client, "Cơ sở dữ liệu có bao nhiêu tín chỉ?")
    follow = ask(client, "Học phần tiên quyết của môn đó là gì?").get_json()["data"]
    assert "INS330" in follow["answer"]
    client.post("/api/qa/reset", json={})
    after = ask(client, "Học phần tiên quyết của môn đó là gì?").get_json()["data"]
    assert after["parts"][0]["status"] == "needs_clarification"


def test_plan_request_runs_agent_and_why_uses_that_run(make_client):
    client = make_client()
    plan = ask(client, "Kỳ sau tôi nên học những môn nào?").get_json()["data"]
    assert plan["parts"][0]["intent"] == "PLAN_REQUEST" and plan["parts"][0]["status"] == "ok", plan["answer"]
    assert plan["run_id"] and plan["verified"] and "Kế hoạch đề xuất" in plan["answer"]
    why = ask(client, "Vì sao hệ thống đề xuất kế hoạch này?").get_json()["data"]
    assert why["parts"][0]["intent"] == "WHY_PLAN" and why["parts"][0]["status"] == "ok" and why["verified"]
    assert any(e["source"] == "agent_run" for e in why["evidence"])
    # INS339 SV001 đã học xong nên không có trong kế hoạch: phải nói rõ, không trả lời chung chung
    other = ask(client, "Vì sao có môn INS339?").get_json()["data"]
    assert other["parts"][0]["status"] == "error"
    assert "không có trong kế hoạch đề xuất" in other["answer"]


def test_chat_widget_only_on_student_pages(make_client):
    assert b'id="qaChat"' in make_client().get("/student").data
    assert b'id="qaChat"' not in make_client("advisor", "advisor-001").get("/advisor").data
