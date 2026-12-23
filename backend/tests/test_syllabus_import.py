"""Nhập đề cương: tách CLO, ghép học phần, ghi hàng loạt, và nội dung phải nguyên văn so với đề cương."""
import json
import re
from pathlib import Path

import pytest
from rdflib import Graph

from backend.app.services.syllabus_import import build_plan, parse_outcomes, squash
from backend.tests.test_training_office_course_creation import BASE, _service

SOURCE = Path(__file__).resolve().parents[2] / "dchp"


def test_parse_outcomes_joins_wrapped_lines():
    items, notes = parse_outcomes("Sau khi học xong học phần, người học có thể:\na. Trình bày kiến thức\ncơ bản về môn.\nb. Vận dụng được.")
    assert items == ["Trình bày kiến thức cơ bản về môn.", "Vận dụng được."] and notes == []


def test_parse_outcomes_repairs_pdf_split_but_keeps_real_lowercase_items():
    broken, notes = parse_outcomes("Sau khi học xong học phần:\na. Mô tả sơ đồ tổ\nb. chức của Đoàn.\nc. Hiểu đạo\nd. đức nghề nghiệp.")
    assert broken == ["Mô tả sơ đồ tổ chức của Đoàn.", "Hiểu đạo đức nghề nghiệp."] and len(notes) == 2
    real, notes = parse_outcomes("Sau khi học xong:\na. xây dựng vốn từ;\nb. giao tiếp thành thạo;\nc. áp dụng kiến thức.")
    assert real == ["xây dựng vốn từ;", "giao tiếp thành thạo;", "áp dụng kiến thức."] and notes == []


ONTO = {"A1": {"name": "Toán rời rạc", "description": "", "outcomes": []},
        "B2": {"name": "Cơ sở dữ liệu", "description": "Cũ", "outcomes": ["x"]},
        "C3": {"name": "Cơ sở dữ liệu nâng cao", "description": "", "outcomes": []},
        "D4": {"name": "Mạng máy tính", "description": "Mô tả mạng", "outcomes": ["Hiểu mạng"]}}


def entry(code, name, desc="Mô tả.", clo="Sau khi học xong:\na. Hiểu."):
    return {"code": code, "name_vi": name, "description": desc, "clo": clo}


def test_plan_matches_by_code_then_by_unique_name():
    plan = build_plan([entry("A1", "Toán rời rạc"), entry("", "Cơ SỞ dữ liệu NÂNG CAO"), entry("ZZ9", "Môn lạ")], ONTO)
    assert [(r.target_code, r.method, r.action) for r in plan] == [("A1", "code", "import"), ("C3", "name", "import"), (None, "", "skip")]


def test_plan_never_guesses_ambiguous_or_missing_description():
    amb = {**ONTO, "E5": {"name": "Cơ sở dữ liệu", "description": "", "outcomes": []}}
    assert build_plan([entry("", "Cơ sở dữ liệu")], amb)[0].action == "skip"
    plan = build_plan([entry("A1", "Toán rời rạc", desc="")], ONTO)[0]
    assert plan.description is None and plan.outcomes == ["Hiểu."]       # mục trống: không điền gì


def test_plan_duplicates_unchanged_and_conflicts():
    plan = build_plan([entry("A1", "Toán rời rạc"), entry("A1", "Toán rời rạc"), entry("D4", "Mạng máy tính", "Mô tả mạng", "Sau khi học xong:\na. Hiểu mạng"),
                       entry("B2", "Cơ sở dữ liệu", "Khác", "Sau khi học xong:\na. Khác")], ONTO)
    assert [r.action for r in plan] == ["import", "skip", "unchanged", "conflict"]
    clash = build_plan([entry("A1", "Toán rời rạc"), entry("A1", "Toán rời rạc", "Khác")], ONTO)
    assert clash[1].action == "skip" and "CONFLICT" in clash[1].reason


def test_import_course_texts_is_one_atomic_save_and_touches_only_text(tmp_path):
    service = _service(tmp_path)
    service.create_course("t", "SOT315", "Môn một", 3, name_en="One")
    service.create_course("t", "INT701", "Môn hai", 2)
    audits = len(json.loads(service.audit_path.read_text(encoding="utf-8")))
    result = service.import_course_texts("imp", [{"code": "SOT315", "description": "Mô tả một", "outcomes": [{"text": "CLO 1"}, {"text": "CLO 2"}]},
                                                  {"code": "INT701", "outcomes": [{"text": "Chỉ CLO"}]}])
    assert result == {"updated": 2, "codes": ["SOT315", "INT701"]}
    assert len(json.loads(service.audit_path.read_text(encoding="utf-8"))) == audits + 1
    saved = Graph().parse(service.ontology_path, format="xml")
    assert [str(o) for o in saved.objects(BASE.CLO_SOT315_b, BASE.cloText)] == ["CLO 2"]
    detail = service.course_detail("SOT315")
    assert (detail["name"], detail["credits"], detail["name_en"], detail["description"]) == ("Môn một", 3, "One", "Mô tả một")
    assert service.course_detail("INT701")["description"] == "" and service.course_detail("INT701")["outcomes"][0]["level"] == ""


def test_import_is_append_only_and_refuses_to_overwrite(tmp_path):
    service = _service(tmp_path)
    service.create_course("t", "SOT315", "Môn một", 3, description="Đã có")
    service.create_course("t", "INT701", "Môn hai", 2)
    before = service.ontology_path.read_bytes()
    with pytest.raises(ValueError, match="COURSE_TEXT_ALREADY_SET:SOT315"):
        service.import_course_texts("imp", [{"code": "INT701", "description": "Mới"}, {"code": "SOT315", "description": "Ghi đè"}])
    assert service.ontology_path.read_bytes() == before                    # lỗi thì không đổi gì, kể cả dòng hợp lệ trước đó
    service.import_course_texts("imp", [{"code": "INT701", "description": "Mới & <đặc biệt>", "outcomes": [{"text": "CLO"}]}])
    after = service.ontology_path.read_bytes()
    marker = before.rfind(b"</rdf:RDF>")
    assert after.startswith(before[:marker])                              # chỉ chèn thêm trước thẻ đóng, không viết lại phần cũ
    assert service.course_detail("INT701")["description"] == "Mới & <đặc biệt>"
    assert service.course_detail("SOT315")["description"] == "Đã có"


def test_import_course_texts_rejects_everything_if_one_row_is_invalid(tmp_path):
    service = _service(tmp_path)
    service.create_course("t", "SOT315", "Môn một", 3)
    before = service.ontology_path.read_bytes()
    with pytest.raises(ValueError):
        service.import_course_texts("imp", [{"code": "SOT315", "description": "ok"}, {"code": "NOPE999", "description": "x"}])
    assert service.ontology_path.read_bytes() == before


@pytest.mark.skipif(not (SOURCE / "dchp_summary.json").exists(), reason="chưa có dchp/dchp_summary.json")
def test_real_syllabi_are_imported_verbatim():
    entries = json.loads((SOURCE / "dchp_summary.json").read_text(encoding="utf-8"))
    source = re.sub(r"\s+", " ", (SOURCE / "dchp_summary.md").read_text(encoding="utf-8"))
    onto = {e["code"]: {"name": e["name_vi"], "description": "", "outcomes": []} for e in entries if e["code"]}
    for row in build_plan(entries, onto):
        if row.action != "import":
            continue
        assert row.description is None or row.description in source        # mô tả nguyên văn
        assert row.outcomes and len(row.outcomes) <= 20 and all(len(o) <= 1000 for o in row.outcomes)
        words = squash(" ".join(row.outcomes)).split(" ")
        assert all(w in source for w in words)                             # CLO không có từ nào ngoài đề cương
