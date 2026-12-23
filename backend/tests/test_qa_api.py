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


def test_follow_up_without_course_name_uses_history(make_client):
    client = make_client()
    ask(client, "môn kỹ thuật lập trình có mấy tín chỉ")
    follow = ask(client, "cho tooi chuẩn đầu ra").get_json()["data"]
    assert follow["parts"][0]["status"] == "ok" and "SOT320" in follow["answer"], follow["answer"]
    other = ask(client, "còn Cơ sở dữ liệu thì sao?").get_json()["data"]      # ý hỏi cũng được nhớ qua session
    assert other["parts"][0]["intent"] == "COURSE_INFO" and other["parts"][0]["status"] == "ok" and "SOT320" not in other["answer"]
    client.post("/api/qa/reset", json={})
    assert ask(client, "cho tôi chuẩn đầu ra").get_json()["data"]["parts"][0]["status"] == "needs_clarification"


def test_plan_request_runs_agent_and_why_uses_that_run(make_client):
    client = make_client()
    plan = ask(client, "Kỳ sau tôi nên học những môn nào?").get_json()["data"]
    assert plan["parts"][0]["intent"] == "PLAN_REQUEST" and plan["parts"][0]["status"] == "ok", plan["answer"]
    assert plan["run_id"] and plan["verified"] and "Kế hoạch đề xuất" in plan["answer"]
    why = ask(client, "Vì sao hệ thống đề xuất kế hoạch này?").get_json()["data"]
    assert why["parts"][0]["intent"] == "WHY_PLAN" and why["parts"][0]["status"] == "ok" and why["verified"]
    assert any(e["source"] == "agent_run" for e in why["evidence"])
    assert "mỗi ý có bằng chứng" not in why["answer"]
    # môn có trong kế hoạch: "Bạn nên học X – Tên (N tín chỉ) vì đây là học phần bắt buộc/tự chọn theo CTĐT …"
    run = app.agent_run_store.load_result(plan["run_id"])
    recommended = run["ranking"]["recommended_plan_id"]
    in_plan = next(c for c in run["candidates"] if c["plan_id"] == recommended)["courses"][0]["course_code"]
    must = ask(client, f"Vì sao tôi phải học {in_plan}?").get_json()["data"]
    assert must["parts"][0]["intent"] == "WHY_PLAN" and must["verified"], must["answer"]
    assert must["answer"].startswith(f"Bạn nên học {in_plan} – ") and " vì đây là học phần " in must["answer"]
    if "học phần điều kiện" not in must["answer"]:          # môn bắt buộc/tự chọn của CTĐT: nói rõ là để tốt nghiệp
        assert "để đủ điều kiện tốt nghiệp" in must["answer"]
    # INS339 SV001 đã học xong nên không có trong kế hoạch: nói rõ lý do bằng lời dễ hiểu, không báo lỗi chung chung
    other = ask(client, "Vì sao có môn INS339?").get_json()["data"]
    assert other["parts"][0]["status"] == "ok" and other["verified"]
    assert "Bạn đã học đạt INS339" in other["answer"] and "không cần đề xuất" in other["answer"]
    # môn chưa đủ điều kiện: "… chưa được đề xuất … vì bạn …", lấy từ quyết định của bộ xét điều kiện, không in mã luật
    run = app.agent_run_store.load_result(plan["run_id"])
    blocked = next(d for d in run["course_space"]["decisions"] if d["status"] == "ineligible"
                   and d["reason_code"] not in ("ALREADY_COMPLETED", "NOT_IN_PROGRAM", "NOISE_COURSE"))
    assert blocked["reason_text"] and "_" not in blocked["reason_text"]
    why_not = ask(client, f"Sao không có môn {blocked['course_code']} trong kế hoạch?").get_json()["data"]
    assert why_not["parts"][0]["intent"] == "WHY_PLAN" and why_not["verified"], why_not["answer"]
    assert f"{blocked['course_code']} – " in why_not["answer"] and "chưa được đề xuất" in why_not["answer"]
    assert blocked["reason_code"] not in why_not["answer"] and "_" not in why_not["answer"]


def test_chat_widget_on_student_and_advisor_pages_only(make_client):
    assert b'data-role="student"' in make_client().get("/student").data
    assert b'data-role="advisor"' in make_client("advisor", "advisor-001").get("/advisor").data


# ----------------------------------------------------------------------------- cố vấn
ADVISOR_CLASS = "65.CNTT-1"


@pytest.fixture
def advisor(make_client, monkeypatch):
    """Cố vấn advisor-001 chỉ được phân công lớp 65.CNTT-1 (SV001..SV079 trong dữ liệu mẫu)."""
    monkeypatch.setattr(app.training_office_service, "assignments",
                        lambda: [{"advisor_username": "advisor-001", "academic_class": ADVISOR_CLASS}])
    return make_client("advisor", "advisor-001")


def _outside_student():
    return next(s for s in app.student_data_service.get_all_students() if s.academic_class != ADVISOR_CLASS)


def test_advisor_failed_courses_then_follow_up_uses_same_student(advisor):
    data = ask(advisor, "SV004 rớt những môn nào?").get_json()["data"]
    assert data["parts"][0]["intent"] == "FAILED_COURSES" and data["verified"] and not data["refused"]
    assert [s["student_id"] for s in data["students"]] == ["004"]
    student = app.student_data_service.get_student("SV004")
    assert all(code in data["answer"] for code in student.failed_courses)          # mọi môn đang nợ đều được liệt kê
    assert "cần môn này làm điều kiện" in data["answer"]                           # cố vấn: kèm học phần bị ảnh hưởng
    assert any(e["source"] == "student_record" for e in data["evidence"])
    follow = ask(advisor, "Sinh viên đó còn thiếu gì để tốt nghiệp?").get_json()["data"]
    assert follow["parts"][0]["intent"] == "GRAD_GAP" and follow["parts"][0]["status"] == "ok"
    assert [s["student_id"] for s in follow["students"]] == ["004"] and "Sinh viên 004" in follow["answer"]


def test_advisor_question_without_student_asks_which_student(advisor):
    data = ask(advisor, "Rớt Cơ sở dữ liệu thì ảnh hưởng gì?").get_json()["data"]
    assert data["parts"][0]["status"] == "needs_clarification" and "sinh viên nào" in data["answer"]
    info = ask(advisor, "Cơ sở dữ liệu có bao nhiêu tín chỉ?").get_json()["data"]      # không cần sinh viên
    assert info["parts"][0]["intent"] == "COURSE_INFO" and info["parts"][0]["status"] == "ok" and info["verified"]


def test_advisor_cannot_ask_about_student_outside_assigned_classes(advisor, tmp_path):
    outside = _outside_student()
    for question in (f"SV{outside.student_id} rớt những môn nào?", f"em {outside.name} rớt môn nào?"):
        data = ask(advisor, question).get_json()["data"]
        assert data["refused"] and data["students"] == [] and "không thuộc các lớp" in data["answer"]
        assert outside.name not in data["answer"]
    assert ask(advisor, "Em còn thiếu gì?", student_id=outside.student_id).status_code == 403   # chặn ở app.py
    log = (tmp_path / "qa_logs" / "turns.jsonl").read_text(encoding="utf-8")
    assert outside.name not in log and outside.student_id not in log                  # nhật ký không lưu tên/mã


def test_student_failed_courses_lists_only_failed_courses(make_client):
    student = next(s for s in app.student_data_service.get_all_students() if len(s.failed_courses or ()) >= 3)
    data = ask(make_client(username=student.student_id), "tôi bị rớt những môn nào").get_json()["data"]
    items = [line for line in data["answer"].splitlines() if line.lstrip().startswith("- ")]
    assert data["verified"] and len(items) == len(set(student.failed_courses)) and "điểm" in items[0]
    assert "chặn" not in data["answer"] and "điều kiện" not in data["answer"]      # không hỏi thì không kể môn bị ảnh hưởng


def _assert_courses_are_named(answer):
    """Trả lời cho nhiều sinh viên: mỗi học phần một dòng con "mã – tên", không chỉ ghi mã."""
    courses = [line for line in answer.splitlines() if line.startswith("  - ")]
    names = {code: data["name"] for code, data in app.recommendation_engine.course_data.items()}
    assert courses and all(names[line[4:].split(" – ")[0]] in line for line in courses)


def test_advisor_batch_plan_for_several_students(advisor):
    data = ask(advisor, "Lập kế hoạch kỳ sau cho SV001, SV003 và SV007").get_json()["data"]
    assert [s["student_id"] for s in data["students"]] == ["001", "003", "007"]
    assert data["parts"][0]["intent"] == "PLAN_REQUEST" and data["parts"][0]["status"] == "ok" and data["verified"]
    lines = [l for l in data["answer"].splitlines() if l.startswith("- 0")]
    assert len(lines) == 3 and all("tín chỉ" in l for l in lines)
    _assert_courses_are_named(data["answer"])
    _assert_courses_are_named(ask(advisor, "SV003 và SV004 còn thiếu gì để tốt nghiệp?").get_json()["data"]["answer"])
    plans = {e["evidence_id"] for e in data["evidence"] if e["evidence_id"].startswith("PLAN_")}
    assert len(plans) == 3                                                         # mỗi em một kế hoạch đã qua validator
    # nhóm không được nhớ: câu sau không nêu sinh viên thì phải hỏi lại
    again = ask(advisor, "Còn thiếu gì để tốt nghiệp?").get_json()["data"]
    assert again["parts"][0]["status"] == "needs_clarification"


def test_advisor_whole_class_failed_summary_and_limits(advisor):
    data = ask(advisor, "Cả lớp có những sinh viên nào đang nợ môn?").get_json()["data"]
    class_size = sum(1 for s in app.student_data_service.get_all_students() if s.academic_class == ADVISOR_CLASS)
    owing = [s for s in app.student_data_service.get_all_students() if s.academic_class == ADVISOR_CLASS and s.failed_courses]
    assert data["verified"] and len(data["students"]) == class_size
    assert f"{len(owing)}/{class_size} sinh viên" in data["answer"]
    assert data["latency_ms"] < 5000                                               # dạng ngắn: không tính môn bị chặn
    plan = ask(advisor, "Lập kế hoạch kỳ sau cho cả lớp").get_json()["data"]
    assert plan["parts"][0]["status"] == "needs_clarification" and "vượt giới hạn" in plan["answer"]


def test_advisor_reset_forgets_current_student(advisor):
    ask(advisor, "SV004 rớt những môn nào?")
    advisor.post("/api/qa/reset", json={})
    data = ask(advisor, "Sinh viên đó còn thiếu gì để tốt nghiệp?").get_json()["data"]
    assert data["parts"][0]["status"] == "needs_clarification"
