import pytest

from backend.app.config import Config
from backend.app.qa import get_course_info
from backend.app.services.ontology_evidence_service import EvidenceSourceError, OntologyEvidenceService
from backend.tests.test_training_office_course_creation import _service

OUTCOMES = [{"text": "Xây dựng được chương trình tường minh", "level": "Vận dụng"},
            {"text": "Sử dụng được kiểu tập trong cài đặt chương trình", "level": "Vận dụng"},
            {"text": "Lựa chọn kỹ thuật lập trình hiệu năng", "level": "Đánh giá"}]


@pytest.fixture
def evidence(tmp_path):
    """Dữ liệu do TrainingOfficeService ghi, đọc lại bằng dịch vụ evidence: kiểm cả đường ghi lẫn đường đọc."""
    office = _service(tmp_path)
    office.create_course("t", "INT100", "Nhập môn", 3)
    office.create_course("t", "INT200", "Phụ trợ", 1)
    office.create_course("t", "SOT315", "Kỹ thuật lập trình nâng cao", 3, name_en="Advanced programming",
                         prerequisites=["INT100"], corequisites=["INT200"],
                         description="Trang bị kiến thức tối ưu mã nguồn.", outcomes=OUTCOMES)
    office.create_course("t", "BARE1", "Chưa có đề cương", 2)
    return OntologyEvidenceService(office.ontology_path)


def test_returns_all_six_items_with_evidence(evidence):
    info = get_course_info(evidence, "sot315", evidence.ontology_version)
    assert (info.name, info.credits) == ("Kỹ thuật lập trình nâng cao", 3.0)
    assert info.prerequisites == ("INT100",) and info.corequisites == ("INT200",)
    assert info.description == "Trang bị kiến thức tối ưu mã nguồn."
    assert [(o.label, o.level) for o in info.outcomes] == [("a", "Vận dụng"), ("b", "Vận dụng"), ("c", "Đánh giá")]
    assert info.missing == () and info.name_en == "Advanced programming"
    for field in ("name", "credits", "prerequisites", "corequisites", "description", "outcomes"):
        assert info.evidence_for(field).triples, field
    texts = {t.object for t in info.evidence_for("outcomes").triples}
    assert "Lựa chọn kỹ thuật lập trình hiệu năng" in texts and "Trang bị kiến thức tối ưu mã nguồn." in texts


def test_missing_text_is_reported_not_invented(evidence):
    info = get_course_info(evidence, "BARE1", evidence.ontology_version)
    assert info.description is None and info.outcomes == ()
    assert info.missing == ("description", "outcomes")
    assert info.prerequisites == () and info.corequisites == ()
    assert info.name == "Chưa có đề cương" and info.credits == 2.0


def test_outcomes_keep_order_even_when_triples_are_unordered(evidence):
    assert [o.text for o in get_course_info(evidence, "SOT315", evidence.ontology_version).outcomes] == [o["text"] for o in OUTCOMES]


def test_fails_closed(evidence):
    with pytest.raises(EvidenceSourceError, match="unknown"):
        get_course_info(evidence, "NOPE999", evidence.ontology_version)
    with pytest.raises(EvidenceSourceError, match="version"):
        get_course_info(evidence, "SOT315", "sha256:stale")


def test_deterministic_evidence_ids(evidence):
    a = get_course_info(evidence, "SOT315", evidence.ontology_version)
    b = get_course_info(evidence, "SOT315", evidence.ontology_version)
    assert {k: v.evidence_id for k, v in a.evidence.items()} == {k: v.evidence_id for k, v in b.evidence.items()}


@pytest.fixture(scope="module")
def real():
    return OntologyEvidenceService(Config.ONTOLOGY_PATH)


def test_real_ontology_reports_what_the_syllabus_left_empty(real):
    """Đề cương ECS330 để trống mục mô tả nhưng có CLO: công cụ phải nói thiếu mô tả, không bịa, và vẫn trả CLO."""
    info = get_course_info(real, "ECS330", real.ontology_version)
    assert info.name and info.credits and "description" in info.missing and "outcomes" not in info.missing
    assert info.outcomes and all(o.text for o in info.outcomes)
    full = get_course_info(real, "SOT315", real.ontology_version)
    assert full.description and full.outcomes and not ({"description", "outcomes"} & set(full.missing))
    assert full.prerequisites == real.get_prerequisite_evidence("SOT315", real.ontology_version).prerequisite_codes


def test_program_specific_relations_are_used_when_program_given(real):
    info = get_course_info(real, "SOT315", real.ontology_version, program_id="CNTT_2023")
    expected = real.get_prerequisite_evidence("SOT315", real.ontology_version, "CNTT_2023")
    assert info.prerequisites == expected.prerequisite_codes and info.program_id == "CNTT_2023"


@pytest.mark.parametrize("code,expected", [("SOT301", 1.0), ("QPAD011", 3.0), ("QPAD02", 2.0), ("QPAD033", 1.0)])
def test_credits_follow_code_rules_not_ontology_zero(real, code, expected):
    """Quyết định 2026-12-23: chatbot trả tín chỉ theo quy tắc của hệ thống, không trả 0 của ontology; ghi rõ nguồn quy tắc."""
    info = get_course_info(real, code, real.ontology_version)
    assert info.credits == expected and info.ontology_credit == 0 and info.credit_rule == "PROGRAM_DISPLAY_CREDITS"
    assert real.get_course_credit_evidence(code, real.ontology_version).catalog_credit != 3.0 or code != "QPAD011"  # validator không đổi


def test_ordinary_course_has_no_credit_rule(real):
    info = get_course_info(real, "SOT315", real.ontology_version)
    assert info.credit_rule is None and info.credits == info.ontology_credit
