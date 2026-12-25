"""Tìm học phần theo tên: viết tắt (tự sinh + file cố vấn duyệt), tên bỏ ngoặc, sai chính tả có ngưỡng, hỏi lại khi không chắc."""
import json

import pytest

from backend.app.config import Config
from backend.app.models.student import StudentProfile
from backend.app.qa import EntityLinker, QAToolRouter
from backend.app.qa.understanding import DEFAULT_ALIASES_PATH, RuleBasedParser, base_name, initials, load_aliases
from backend.app.services.ontology_evidence_service import OntologyEvidenceService
from backend.app.services.recommendation_engine import RecommendationEngine


@pytest.fixture(scope="module")
def engine():
    return RecommendationEngine(Config.ONTOLOGY_PATH)


@pytest.fixture(scope="module")
def linker(engine):
    return EntityLinker(engine.course_data)


def code_by_name(engine, name):
    codes = [c for c, d in engine.course_data.items() if base_name(d["name"]) == base_name(name)]
    assert codes, name
    return codes


def only(linker, text):
    found = linker.link(text)
    assert len(found) == 1, (text, found)
    return found[0]


def test_initials_are_generated_from_ontology_names():
    assert initials("Cơ sở dữ liệu") == {"csdl"}
    assert initials("Cấu trúc dữ liệu và giải thuật") == {"ctdlvgt", "ctdlgt"}
    assert initials("Thị giác máy tính (LT+TH)") == {"tgmt"}
    assert initials("Học máy") == set()                       # 2 chữ cái: quá dễ trùng, không tự sinh


@pytest.mark.parametrize("text,name", [
    ("môn CSDL cần học trước gì", "Cơ sở dữ liệu"),
    ("rớt mmt thì sao", "Mạng máy tính"),
    ("TTNT mấy tín chỉ", "Trí tuệ nhân tạo"),
])
def test_auto_abbreviations(engine, linker, text, name):
    m = only(linker, text)
    assert m.method == "abbrev" and m.code in code_by_name(engine, name)


@pytest.mark.parametrize("text,name", [
    ("OOP mấy tín chỉ", "Lập trình hướng đối tượng"),
    ("tiên quyết của CTDL&GT", "Cấu trúc dữ liệu và giải thuật"),
    ("môn AI cần học trước gì", "Trí tuệ nhân tạo"),
    ("triết mấy tín chỉ", "Triết học Mác-Lênin"),
])
def test_curated_aliases(engine, linker, text, name):
    m = only(linker, text)
    assert m.method == "alias" and m.code in code_by_name(engine, name)


def test_case_sensitive_alias_does_not_match_ordinary_word(linker):
    assert linker.link("Bạn là ai và ai đã tạo ra bạn?") == ()


def test_alias_file_points_only_to_names_that_exist_in_ontology(engine):
    names = {base_name(d["name"]) for d in engine.course_data.values()}
    entries = load_aliases(DEFAULT_ALIASES_PATH)
    assert entries and all(base_name(e["course_name"]) in names for e in entries), \
        [e for e in entries if base_name(e["course_name"]) not in names]
    assert json.loads(DEFAULT_ALIASES_PATH.read_text(encoding="utf-8"))["version"]


def test_alias_to_unknown_name_is_ignored_not_invented(engine):
    linker = EntityLinker(engine.course_data, aliases=[{"alias": "XYZW", "course_name": "Môn không tồn tại"}])
    assert linker.link("XYZW mấy tín chỉ") == ()


def test_name_without_parenthetical_part(engine, linker):
    m = only(linker, "Thị giác máy tính có mấy tín chỉ")
    assert m.code in code_by_name(engine, "Thị giác máy tính (LT+TH)")


def test_numeric_course_codes_are_recognised(engine, linker):
    numeric = next((c for c in engine.course_data if c.isdigit()), None)
    if numeric is None:
        pytest.skip("ontology không có mã học phần chỉ gồm số")
    assert only(linker, f"thay {numeric} bằng môn nào").code == numeric


def test_typo_in_name_is_linked_with_score(engine, linker):
    m = only(linker, "cơ sở dữ liu mấy tín chỉ")
    assert m.method == "fuzzy" and m.code in code_by_name(engine, "Cơ sở dữ liệu") and m.score < 1


def test_low_confidence_typo_asks_instead_of_guessing(engine):
    linker = EntityLinker(engine.course_data)
    linker.FUZZY_ACCEPT = 0.99                                 # ép độ tin cậy "thấp"
    m = only(linker, "cơ sở dữ liu mấy tín chỉ")
    assert m.code is None and m.uncertain and m.candidates == tuple(code_by_name(engine, "Cơ sở dữ liệu"))


@pytest.mark.parametrize("text", [
    "Cho toi biet tien do tot nghiep va nhung hoc phan con thieu.",   # cụm từ thường giống tên "Đồ án tốt nghiệp"
    "Hay lap ke hoach hoc tap cho hoc ky toi cua toi.",
    "Kỹ thuật chế tạo tên lửa có bao nhiêu tín chỉ?",
    "Điện toán lượng tử ứng dụng 9",
])
def test_fuzzy_does_not_invent_courses(linker, text):
    assert linker.link(text) == ()


def test_fuzzy_only_runs_when_nothing_exact_was_found(linker):
    assert [m.method for m in linker.link("môn Cơ sở dữ liệu và môn khác")] == ["name"]


def test_router_asks_when_typo_is_uncertain(engine):
    service = OntologyEvidenceService(Config.ONTOLOGY_PATH, graph=engine.graph)
    student = StudentProfile(student_id="QA_L", name="t", year_admitted=2023, major="Công nghệ thông tin",
                             specialization="Công nghệ phần mềm", current_semester=3, academic_class="65_TTMMT")
    router = QAToolRouter(engine, service)
    original = EntityLinker.FUZZY_ACCEPT
    EntityLinker.FUZZY_ACCEPT = 0.99
    try:
        outcome = router.answer(student, "cơ sở dữ liu có mấy tín chỉ?").outcomes[0]
    finally:
        EntityLinker.FUZZY_ACCEPT = original
    assert outcome.status == "needs_clarification" and outcome.clarification["reason"] == "course_uncertain"
    assert outcome.clarification["candidates"] == code_by_name(engine, "Cơ sở dữ liệu")


def test_full_name_beats_name_without_parenthetical(engine, linker):
    full = [c for c, d in engine.course_data.items() if d["name"] == "Công nghệ phần mềm"]
    assert full and only(linker, "Công nghệ phần mềm mấy tín chỉ").code == full[0]


def test_typo_inside_parenthetical_picks_the_right_variant(engine, linker):
    variants = code_by_name(engine, "Giáo dục thể chất")
    assert len(variants) > 1
    assert only(linker, "Giáo dục thể chất mấy tín chỉ").ambiguous                 # không nói rõ môn nào: hỏi lại
    target = next(c for c in variants if "Taekwondo" in engine.course_data[c]["name"])
    assert only(linker, "Môn Giáo dục thể chất (aTekwondo) có bao nhiêu tín chỉ?").code == target


@pytest.mark.parametrize("question, code", [
    ("Kinh tế vĩ mô là gì", "ECS330"),
    ("Kinh tế vi mô là gì", "ECS329"),
    ("kinh te vi mo la gi", None),              # không dấu: không phân biệt được, phải hỏi lại
])
@pytest.mark.parametrize("scope", [frozenset(), frozenset({"ECS329", "ECS330"})])
def test_names_differing_only_in_accents_follow_the_typed_accents(question, code, scope):
    linker = EntityLinker({"ECS329": {"name": "Kinh tế vi mô"}, "ECS330": {"name": "Kinh tế vĩ mô"}}, scope, aliases=[])
    (mention,) = linker.link(question)
    assert mention.code == code
    # Bộ phân tích tách mệnh đề trên bản đã bỏ dấu: dấu của câu gốc vẫn phải tới được bước khớp tên
    (parsed,) = RuleBasedParser(linker).parse("Chào bạn! " + question + "?").intents
    assert [m.code for m in parsed.mentions] == [code]
    if code is None:
        assert set(mention.candidates) == {"ECS329", "ECS330"}
