"""Chatbot cho cố vấn: nhận diện sinh viên trong câu hỏi, ý định "môn đã rớt", tool FAILED_COURSES, câu trả lời
nhiều sinh viên (dạng ngắn) và bộ kiểm tra với mã sinh viên."""
import pytest

from backend.app.config import Config
from backend.app.models.student import CourseAttempt, StudentProfile
from backend.app.qa import EntityLinker, QAToolRouter, RuleBasedParser
from backend.app.qa import understanding as U
from backend.app.qa.answer import Section, compose_sections, compose_student_problem, verify_text, Fact
from backend.app.qa.failed_courses import find_failed_courses
from backend.app.qa.students import PLACEHOLDER, StudentLinker, fold
from backend.app.services.ontology_evidence_service import OntologyEvidenceService
from backend.app.services.recommendation_engine import RecommendationEngine


def profile(sid, name, cls="65.CNTT-1", **kw):
    return StudentProfile(student_id=sid, name=name, year_admitted=2023, major="Công nghệ thông tin",
                          specialization="Công nghệ phần mềm", current_semester=5, academic_class=cls, **kw)


SCOPE = [profile("001", "Nguyễn Văn An"), profile("002", "Trần Thị Bình"), profile("003", "Lê Văn An"),
         profile("004", "Phạm Minh Châu"), profile("012", "Sinh viên 12", cls="65.CNTT-2")]
ROSTER = [s.student_id for s in SCOPE] + ["101", "68130001"]          # 101, 68130001: sinh viên lớp khác


@pytest.fixture
def linker():
    return StudentLinker(SCOPE, ROSTER)


# ----------------------------------------------------------------------------- nhận diện sinh viên
def test_fold_keeps_length_for_span_mapping():
    text = "Đỗ Thị Hằng, lớp 65.CNTT-1!"
    assert len(fold(text)) == len(text) and fold(text).startswith("do thi hang")


@pytest.mark.parametrize("question,expected", [
    ("SV001 rớt những môn nào?", ["001"]),
    ("sv 1 rớt môn nào", ["001"]),                                         # bỏ số 0 đầu
    ("mssv 004 còn thiếu gì", ["004"]),
    ("Nguyễn Văn An còn thiếu gì để tốt nghiệp?", ["001"]),               # họ tên đầy đủ, có dấu
    ("nguyen van an con thieu gi", ["001"]),                               # không dấu
    ("em Bình rớt môn nào", ["002"]),                                      # tên gọi sau từ xưng hô
    ("Lập kế hoạch cho SV001, 002 và 4", ["001", "002", "004"]),           # danh sách nối tiếp
    ("Sinh viên 12 rớt môn nào", ["012"]),
])
def test_linker_resolves_students_in_scope(linker, question, expected):
    link = linker.link(question)
    assert link.problem is None and [s.student_id for s in link.students] == expected


def test_masked_question_hides_names_and_ids(linker):
    link = linker.link("Nguyễn Văn An và SV004 rớt môn nào?")
    assert "Nguyễn" not in link.masked_question and "004" not in link.masked_question
    assert link.masked_question.count(PLACEHOLDER) == 2


def test_class_and_whole_class(linker):
    link = linker.link("Lập kế hoạch kỳ sau cho lớp 65.CNTT-1")
    assert link.kinds == ("class",) and {s.student_id for s in link.students} == {"001", "002", "003", "004"}
    assert linker.link("cả lớp có ai nợ môn").problem["reason"] == "class_ambiguous"      # cố vấn có 2 lớp: hỏi lớp nào
    one_class = StudentLinker(SCOPE[:4], ROSTER).link("cả lớp có ai nợ môn")
    assert one_class.problem is None and len(one_class.students) == 4


def test_ambiguous_given_name_asks_back(linker):
    link = linker.link("em An rớt môn nào")
    assert link.problem["reason"] == "student_ambiguous"
    assert {c["student_id"] for c in link.problem["candidates"]} == {"001", "003"}


@pytest.mark.parametrize("question", ["SV101 rớt môn nào", "mssv 68130001", "SV999 rớt môn nào", "em Hoàng Văn Z rớt môn nào"])
def test_students_outside_scope_or_unknown_are_refused_alike(linker, question):
    link = linker.link(question)
    assert link.problem["reason"] == "student_not_in_scope" and not link.students


@pytest.mark.parametrize("question", ["Em còn thiếu môn nào?", "SV004 15 tín chỉ thì sao", "Cho em hỏi CSDL có mấy tín chỉ",
                                      "Kỳ sau học 2 môn được không"])
def test_ordinary_numbers_and_pronouns_are_not_students(linker, question):
    link = linker.link(question)
    assert link.problem is None and [s.student_id for s in link.students] in ([], ["004"])
    assert "15" in linker.link("SV004 15 tín chỉ thì sao").masked_question


# ----------------------------------------------------------------------------- ý định FAILED_COURSES
@pytest.fixture(scope="module")
def engine():
    return RecommendationEngine(Config.ONTOLOGY_PATH)


@pytest.fixture(scope="module")
def service(engine):
    return OntologyEvidenceService(Config.ONTOLOGY_PATH, graph=engine.graph)


@pytest.fixture(scope="module")
def parser(engine):
    return RuleBasedParser(EntityLinker(engine.course_data))


@pytest.mark.parametrize("question,intents", [
    ("sinh viên rớt những môn nào?", [U.FAILED_COURSES]),
    ("Em đã rớt những môn nào?", [U.FAILED_COURSES]),
    ("liệt kê các môn bị rớt", [U.FAILED_COURSES]),
    ("sinh viên đang nợ môn gì", [U.FAILED_COURSES]),
    ("Rớt Cơ sở dữ liệu thì ảnh hưởng những môn nào?", [U.IMPACT]),        # nêu học phần -> IMPACT
    ("trượt CSDL thì kẹt môn nào", [U.IMPACT]),
    ("sinh viên rớt môn nào và còn thiếu gì để tốt nghiệp", [U.FAILED_COURSES, U.GRAD_GAP]),
    ("Tôi còn nợ những môn bắt buộc nào của chương trình đào tạo?", [U.GRAD_GAP]),   # câu cũ của benchmark giữ nguyên
])
def test_failed_courses_intent(parser, question, intents):
    assert [i.intent for i in parser.parse(question).intents] == intents


# ----------------------------------------------------------------------------- tool + câu trả lời
def attempt(code, name, grade, status, n=1):
    return CourseAttempt(course_code=code, course_name=name, grade=grade, status=status, semester_taken=1, attempt_number=n,
                         academic_year="2024-2025")


@pytest.fixture
def failing_student():
    return profile("004", "Phạm Minh Châu", passed_courses=["SOT315", "MAT327"], failed_courses=["INS326", "SSH313"],
                   course_grades={"MAT327": 5.8},
                   course_attempts=[attempt("INS326", "CTDL", 2.5, "Chưa đạt"), attempt("INS326", "CTDL", 3.7, "Chưa đạt", 2),
                                    attempt("SSH313", "PLDC", 4.7, "Chưa đạt"), attempt("MAT327", "Toán 1", 4.5, "Chưa đạt"),
                                    attempt("MAT327", "Toán 1", 5.8, "Đạt", 2), attempt("SOT315", "NMLT", 8, "Đạt")])


def test_find_failed_courses_owed_recovered_and_blocks(engine, service, failing_student):
    r = find_failed_courses(engine, service, failing_student, service.ontology_version)
    assert [c.code for c in r.owed] == ["INS326", "SSH313"] and [c.code for c in r.recovered] == ["MAT327"]
    ins326 = r.owed[0]
    assert [a.grade for a in ins326.attempts] == [2.5, 3.7] and r.recovered[0].passed_grade == 5.8
    assert ins326.blocks                                                # CTDL là tiên quyết của học phần sau
    assert r.record_hash.startswith("sha256:")
    fast = find_failed_courses(engine, service, failing_student, service.ontology_version, with_blocks=False)
    assert all(not c.blocks for c in fast.owed) and fast.record_hash == r.record_hash


def test_failed_answer_single_and_brief_are_verified(engine, service, failing_student):
    router = QAToolRouter(engine, service)
    other = profile("002", "Trần Thị Bình")
    parsed = router.parse(failing_student, "sinh viên rớt những môn nào?")
    one = compose_sections("q", [Section(failing_student, router.run(failing_student, parsed))], {}, engine.course_data)
    assert one.verified and "Sinh viên 004" in one.text and "INS326" in one.text and "cần môn này làm điều kiện" in one.text
    assert "bạn" not in one.text.split("\n", 2)[1]                      # cố vấn hỏi: gọi "sinh viên", không gọi "bạn"
    sections = [Section(s, router.run(s, parsed, detail=False)) for s in (failing_student, other)]
    many = compose_sections("q", sections, {}, engine.course_data)
    assert many.verified and "1/2 sinh viên" in many.text and "- 1 sinh viên còn lại không nợ" in many.text
    names = {c: engine.course_data[c]["name"] for c in ("INS326", "SSH313")}
    assert (f"004 – Phạm Minh Châu: nợ 2 học phần:\n  - INS326 – {names['INS326']} (2.5, 3.7)\n"
            f"  - SSH313 – {names['SSH313']} (4.7)") in many.text         # ghi rõ tên môn, không chỉ mã


def test_router_without_student_asks_for_student_but_answers_course_info(engine, service):
    router = QAToolRouter(engine, service)
    gap = router.run(None, router.parse(None, "còn thiếu gì để tốt nghiệp?"))
    assert gap.outcomes[0].status == "needs_clarification" and gap.outcomes[0].clarification["reason"] == "student_missing"
    info = router.run(None, router.parse(None, "Cơ sở dữ liệu có bao nhiêu tín chỉ?"))
    assert info.outcomes[0].status == "ok"


def test_verifier_accepts_student_ids_only_when_registered():
    text = "Sinh viên SV0012 – A: nợ INS326."
    facts = [Fact("course", "INS326", ("E1",))]
    assert verify_text(text, facts) == ("course_without_evidence:SV0012",)
    assert verify_text(text, facts + [Fact("student", "SV0012", ("STUDENT_REF_SV0012",))]) == ()


def test_out_of_scope_answer_does_not_echo_the_student():
    answer = compose_student_problem("SV101 rớt môn nào", {"reason": "student_not_in_scope", "mention": "SV101"}, {})
    assert answer.refused and answer.verified and "SV101" not in answer.text


def test_progress_analyzer_reads_chua_dat_status_even_with_grade_above_4():
    """Lỗi cũ: "đ" bị bỏ khi bỏ dấu nên "Chưa đạt" thành "chua at"; lần học "Chưa đạt" điểm 4.6 bị coi là đạt
    (tiến độ tốt nghiệp bỏ sót môn nợ)."""
    from backend.app.services.progress_risk_analyzer import ProgressRiskAnalyzer
    a = ProgressRiskAnalyzer(None)
    fail = attempt("PHY311", "TH Vật lý", 4.6, "Chưa đạt")
    ok = attempt("PHY311", "TH Vật lý", 6.0, "Đạt", 2)
    assert a._text("Chưa đạt") == "chua dat" and not a._is_passed(fail) and a._is_failed(fail)
    assert a._is_passed(ok) and not a._is_failed(ok)
    assert a._is_passed(attempt("X", "x", 0.0, "Miễn")) and not a._is_failed(attempt("X", "x", 0.0, "Không tính điểm"))
