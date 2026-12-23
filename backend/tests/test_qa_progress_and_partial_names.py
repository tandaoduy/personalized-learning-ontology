"""Chatbot: hỏi trễ tiến độ / cần học gấp môn nào (có kết luận), danh sách môn còn thiếu theo thứ tự I → II → III,
tên môn gọi thiếu ("môn an toàn") được dò trong danh mục học phần để hỏi lại (môn trong CTĐT của sinh viên đứng trước),
câu hỏi về CTĐT và học phần ngoài CTĐT (sinh viên vẫn được tìm hiểu), và câu "vì sao phải học môn X"."""
import pytest

from backend.app.models.student import StudentProfile
from backend.app.qa import EntityLinker, RuleBasedParser
from backend.app.qa import understanding as U
from backend.app.services.progress_risk_analyzer import block_order


# ------------------------------------------------------------------ thứ tự khối kiến thức
def test_block_order_follows_program_numbering_not_string_order():
    blocks = ["II.3", "I.1", "II.1", "III.1", "I.3", "II.10", "II.2", "IV.1", "khác"]
    assert sorted(blocks, key=block_order) == ["I.1", "I.3", "II.1", "II.2", "II.3", "II.10", "III.1", "IV.1", "khác"]


# ------------------------------------------------------------------ hiểu câu hỏi (chỉ bộ luật)
@pytest.fixture(scope="module")
def parser():
    data = {"NEC326": {"name": "An toàn và bảo mật thông tin"}, "NEC340": {"name": "An toàn mạng máy tính"},
            "MAT327": {"name": "Toán 1"}, "SOT332": {"name": "Toán rời rạc"}, "OUT001": {"name": "An toàn lao động"},
            "QPAD011": {"name": "Giáo dục quốc phòng - an ninh 1 (Đường lối quốc phòng)"},
            "SOT349": {"name": "Công nghệ phần mềm"}}
    scope = frozenset({"NEC326", "NEC340", "MAT327", "SOT332", "QPAD011", "SOT349"})      # OUT001 ngoài CTĐT
    return RuleBasedParser(EntityLinker(data, scope, aliases=[]))


@pytest.mark.parametrize("question,focus", [
    ("tôi có bị trễ tiến độ không vậy", "progress"),
    ("em có đang học đúng tiến độ không", "progress"),
    ("tiến độ học tập của em thế nào", "progress"),
    ("với tình hình này tôi cần học gấp những môn gì", "priority"),
    ("nên ưu tiên học môn nào trước", "priority"),
    ("Em còn thiếu gì để tốt nghiệp?", None),
    ("Cho tôi biết tiến độ tốt nghiệp và những học phần còn thiếu.", None),   # "tiến độ tốt nghiệp" = còn thiếu gì
])
def test_progress_and_priority_questions(parser, question, focus):
    item = parser.parse(question).intents[0]
    assert item.intent == U.GRAD_GAP and item.params.get("focus") == focus


@pytest.mark.parametrize("question,intent", [
    ("Lập kế hoạch học đúng tiến độ cho tôi", U.PLAN_REQUEST),       # ràng buộc của kế hoạch, không phải hỏi trễ tiến độ
    ("Kỳ sau học gì để kịp tiến độ", U.PLAN_REQUEST),
    ("rioooif nên chọn những môn gì để rút ngắn", U.ACCELERATE),
])
def test_progress_words_inside_other_requests_keep_their_intent(parser, question, intent):
    assert parser.parse(question).intents[0].intent == intent


def test_partial_name_lists_program_courses_first_then_other_courses_and_never_guesses(parser):
    item = parser.parse("môn an toàn là học gì vậy").intents[0]
    assert item.intent == U.COURSE_INFO
    (mention,) = item.mentions
    assert mention.code is None and mention.method == "partial"
    assert mention.candidates == ("NEC326", "NEC340", "OUT001")       # "An toàn lao động" ngoài CTĐT: đứng sau
    one = parser.parse("môn bảo mật có mấy tín chỉ").intents[0].mentions[0]
    assert one.code is None and one.uncertain and one.candidates == ("NEC326",)   # một môn: vẫn hỏi xác nhận
    toan = parser.parse("môn toán có tiên quyết không").intents[0].mentions[0]
    assert toan.candidates == ("MAT327", "SOT332")


@pytest.mark.parametrize("question", [
    "Các môn Dương Văn Nam bị rớt là gì?",                  # tên người không được khớp vào giữa tên môn ("Đường lối")
    "Cho tôi mô tả học phần Kỹ thuật chế tạo tên lửa.",     # tên dài hơn không có trong ontology: không đoán
    "Tiên quyết của môn này là gì?",
])
def test_partial_name_does_not_fire_on_people_unknown_courses_or_pronouns(parser, question):
    assert all(m.method != "partial" for i in parser.parse(question).intents for m in i.mentions)


def test_partial_name_works_without_a_program_and_keeps_hoc_as_a_verb():
    linker = EntityLinker({"NEC326": {"name": "An toàn và bảo mật thông tin"}}, aliases=[])
    (mention,) = linker.link("môn an toàn là học gì")
    assert mention.method == "partial" and mention.candidates == ("NEC326",)
    eco = EntityLinker({"POL309": {"name": "Kinh tế Chính trị Mác - Lênin"}, "ECS372": {"name": "Nhập môn Kinh tế học"}},
                       frozenset({"POL309"}), aliases=[])
    assert eco.link("môn kinh tế học gì")[0].candidates == ("POL309", "ECS372")      # "học gì": hỏi cả hai môn
    assert eco.link("môn kinh tế học có mấy tín chỉ")[0].candidates == ("ECS372",)   # "Kinh tế học" là tên môn


# ------------------------------------------------------------------ trả lời qua API (dữ liệu thật, chỉ bộ luật)
@pytest.fixture
def ask(tmp_path, monkeypatch):
    from backend.app.app import app
    from backend.app.routes import qa_routes
    from backend.app.services.agent_run_store import AgentRunStore
    app.config.update(TESTING=True)
    app.agent_run_store = AgentRunStore(tmp_path / "agent-runs")
    monkeypatch.setattr(qa_routes, "LOG_PATH", tmp_path / "qa_logs" / "turns.jsonl")
    app.qa_llm_call = None

    def run(question, username="SV055"):
        client = app.test_client()
        with client.session_transaction() as auth:
            auth["role"], auth["username"] = "student", username
        return client.post("/api/qa/ask", json={"question": question}).get_json()["data"]
    return run


def _student_with_debts():
    from backend.app.app import app
    for i in range(1, 400):
        st = app.student_data_service.get_student(f"SV{i:03d}")
        if st is not None and len(st.failed_courses or []) >= 2:
            return st.student_id
    pytest.skip("không có sinh viên nào đang nợ môn trong dữ liệu")


@pytest.mark.integration
def test_behind_schedule_answer_starts_with_a_conclusion(ask):
    sid = _student_with_debts()
    data = ask("tôi có bị trễ tiến độ không vậy", sid)
    assert data["verified"] and data["parts"][0]["intent"] == U.GRAD_GAP, data["answer"]
    assert data["answer"].startswith("Kết luận: có, bạn đang chậm tiến độ")
    assert "- Học phần đã rớt cần học lại (" in data["answer"] and "\n  - " in data["answer"]


@pytest.mark.integration
def test_urgent_courses_answer_lists_retakes_in_priority_order(ask):
    sid = _student_with_debts()
    data = ask("với tình hình này tôi cần học gấp những môn gì", sid)
    assert data["verified"], data["answer"]
    assert data["answer"].startswith("Kết luận: bạn nên ưu tiên ")
    lines = data["answer"].splitlines()
    blocking = [i for i, line in enumerate(lines) if line.startswith("- Học lại môn đã rớt mà học phần khác cần")]
    other = [i for i, line in enumerate(lines) if line.startswith("- Học lại môn đã rớt khác")]
    if blocking and other:
        assert blocking[0] < other[0]


@pytest.mark.integration
def test_missing_required_courses_are_grouped_i_before_ii_one_course_per_line(ask):
    data = ask("Em còn thiếu gì để tốt nghiệp?", "SV028")
    assert data["verified"], data["answer"]
    groups = [line.strip()[2:].split(" ")[0] for line in data["answer"].splitlines() if line.startswith("  - ") and line[4:5] in "IV"]
    assert groups == sorted(groups, key=block_order)
    for line in data["answer"].splitlines():
        if line.startswith("    - "):                                 # mỗi môn một dòng: "mã – tên – N tín chỉ"
            assert line.count(" – ") >= 2 and " tín chỉ" in line


# ------------------------------------------------------------------ hỏi về CTĐT (PROGRAM_INFO)
@pytest.mark.parametrize("question,intent", [
    ("có bao nhiêu môn toán", U.PROGRAM_INFO),
    ("bao nhiêu học phần đại cương", U.PROGRAM_INFO),
    ("bên chương trình khoa học máy tính học những môn gì", U.PROGRAM_INFO),
    ("có bao nhiêu học phần tự chọn thể chất'", U.PROGRAM_INFO),
    ("học kỳ 3 có những môn nào", U.PROGRAM_INFO),
    ("các môn khối ngoại ngữ", U.PROGRAM_INFO),
    ("trường có những chương trình đào tạo nào", U.PROGRAM_INFO),
    ("có môn học máy không", U.PROGRAM_INFO),
    ("Toán rời rạc có bao nhiêu tín chỉ", U.COURSE_INFO),                    # hỏi một môn cụ thể
    ("Liệt kê các học phần bắt buộc tôi chưa hoàn thành.", U.UNKNOWN),        # tình trạng của mình, không phải CTĐT
    ("Kỳ sau tôi nên học những môn nào?", U.PLAN_REQUEST),
    ("em có môn nào bị rớt không", U.FAILED_COURSES),
])
def test_program_questions_are_routed_to_program_info(parser, question, intent):
    assert parser.parse(question).intents[0].intent == intent


def _program(sid):
    from backend.app.app import app
    from backend.app.qa.program_context import resolve_student_program
    st = app.student_data_service.get_student(sid)
    return app.recommendation_engine, st, resolve_student_program(app.recommendation_engine, st)


@pytest.mark.integration
def test_general_education_count_matches_the_program_in_ontology(ask):
    engine, st, prog = _program("SV040")
    expected = sorted(c for c, e in prog.program["courses"].items()
                      if c in prog.scope and e["block"].startswith("I."))
    data = ask("bao nhiêu học phần đại cương", "SV040")
    assert data["verified"] and data["parts"][0]["intent"] == U.PROGRAM_INFO, data["answer"]
    assert data["answer"].startswith(f"Kết luận: CTĐT của bạn ({prog.program_id}) có {len(expected)} học phần thuộc khối giáo dục đại cương")
    listed = [line.split(" – ")[0].strip()[2:] for line in data["answer"].splitlines() if line.startswith("  - ")]
    assert sorted(listed) == expected
    groups = [line[2:].split(" ")[0] for line in data["answer"].splitlines() if line.startswith("- ")]
    assert all(g.startswith("I.") for g in groups) and groups == sorted(groups, key=block_order)


@pytest.mark.integration
def test_course_name_keyword_and_elective_requirement(ask):
    toan = ask("có bao nhiêu môn toán", "SV040")
    assert toan["verified"] and "có tên “Toán”" in toan["answer"], toan["answer"]
    names = [line.split(" – ")[1] for line in toan["answer"].splitlines() if line.startswith("  - ")]
    assert names and all(n.startswith("Toán") for n in names)
    pe = ask("có bao nhiêu học phần tự chọn thể chất", "SV040")
    assert pe["verified"] and "chỉ cần chọn đủ" in pe["answer"] and "tổng" not in pe["answer"].splitlines()[0], pe["answer"]
    missing = ask("có bao nhiêu môn hóa học?", "SV040")
    assert missing["verified"] and "không có học phần có tên “hóa học”" in missing["answer"].lower()


@pytest.mark.integration
def test_other_program_overview_and_program_list(ask):
    data = ask("bên chương trình khoa học máy tính học những môn gì", "SV040")
    assert data["verified"] and "(KHMT_2026)" in data["answer"] and "Các khối kiến thức:" in data["answer"], data["answer"]
    listing = ask("trường có những chương trình đào tạo nào", "SV040")
    assert listing["verified"] and "KHMT_2026" in listing["answer"] and "CNTT_2023" in listing["answer"]


# ------------------------------------------------------------------ học phần ngoài CTĐT của sinh viên
def _outside_course(sid, name):
    engine, st, prog = _program(sid)
    code = next(c for c, d in engine.course_data.items() if d.get("name") == name)
    assert code not in prog.program["courses"]
    return code, prog.program_id


@pytest.mark.integration
def test_course_outside_the_program_can_still_be_looked_up(ask):
    code, own = _outside_course("SV040", "Học máy")
    data = ask("Học máy có mấy tín chỉ", "SV040")
    assert data["verified"], data["answer"]
    head = data["answer"].splitlines()[0]
    assert head.startswith(f"Học phần {code} – Học máy (ngoài CTĐT {own} của bạn; thuộc CTĐT ") and "theo CTĐT" not in head
    assert "- Số tín chỉ: 3 tín chỉ." in data["answer"]


@pytest.mark.integration
def test_name_search_lists_courses_outside_the_program(ask):
    code, _ = _outside_course("SV040", "Học máy")
    data = ask("có môn học máy không", "SV040")
    assert data["verified"] and data["parts"][0]["intent"] == U.PROGRAM_INFO, data["answer"]
    lines = data["answer"].splitlines()
    assert "không có học phần có tên “học máy”" in lines[0] and "vẫn có thể tìm hiểu" in lines[0]
    assert lines[1].startswith(f"- {code} – Học máy – 3 tín chỉ (thuộc CTĐT ")            # trùng tên đứng đầu
    assert "Khoa học máy tính" not in data["answer"]                                     # "khoa học máy tính" ≠ "học máy"
    assert "Học máy học gì?" in lines[-1]


@pytest.mark.integration
def test_partial_name_question_offers_courses_inside_and_outside_the_program(ask):
    data = ask("môn kinh tế học gì", "SV040")
    answer = data["answer"]
    assert "Trong CTĐT của bạn" in answer and "Ngoài CTĐT của bạn" in answer, answer
    assert answer.index("POL309") < answer.index("Ngoài CTĐT của bạn") < answer.index("ECS372")
