import pytest
from rdflib import Graph, Literal, RDF, OWL

from backend.tests.test_training_office_course_creation import BASE, _service

OUTCOMES = [{"text": "Xây dựng được chương trình tường minh", "level": "Vận dụng"},
            {"text": "Lựa chọn kỹ thuật lập trình hiệu năng", "level": "Đánh giá"}]


def test_create_persists_description_and_outcomes_in_order(tmp_path):
    service = _service(tmp_path)
    created = service.create_course("t", "SOT315", "Kỹ thuật lập trình nâng cao", 3,
                                    description="Trang bị kiến thức tối ưu mã nguồn.", outcomes=OUTCOMES)
    assert created["description"] == "Trang bị kiến thức tối ưu mã nguồn."
    assert [(o["label"], o["order"], o["level"]) for o in created["outcomes"]] == [("a", 1, "Vận dụng"), ("b", 2, "Đánh giá")]
    saved = Graph().parse(service.ontology_path, format="xml")
    assert (BASE.CLO_SOT315_b, BASE.cloText, Literal("Lựa chọn kỹ thuật lập trình hiệu năng")) in saved
    assert (BASE.SOT315, BASE.hasLearningOutcome, BASE.CLO_SOT315_a) in saved
    assert (BASE.CLO_SOT315_a, RDF.type, BASE.CourseLearningOutcome) in saved
    assert (BASE.hasLearningOutcome, RDF.type, OWL.ObjectProperty) in saved
    assert (BASE.courseDescription, RDF.type, OWL.DatatypeProperty) in saved


def test_text_fields_are_optional_and_empty_by_default(tmp_path):
    service = _service(tmp_path)
    created = service.create_course("t", "INT701", "Chuyên đề", 3)
    assert created["description"] == "" and created["outcomes"] == []
    saved = Graph().parse(service.ontology_path, format="xml")
    assert not list(saved.objects(BASE.INT701, BASE.hasLearningOutcome))


def test_update_replaces_outcomes_removes_old_nodes_and_keeps_untouched_fields(tmp_path):
    service = _service(tmp_path)
    service.create_course("t", "SOT315", "Môn", 3, description="Mô tả", outcomes=OUTCOMES)
    updated = service.update_course("t", "SOT315", "Môn", 3, [], [], outcomes=[{"text": "Chỉ còn một CLO", "level": ""}])
    assert updated["description"] == "Mô tả"                      # không gửi => giữ nguyên
    assert [o["text"] for o in updated["outcomes"]] == ["Chỉ còn một CLO"]
    saved = Graph().parse(service.ontology_path, format="xml")
    assert (BASE.CLO_SOT315_b, None, None) not in saved            # nút CLO cũ bị xóa hẳn
    assert not list(saved.objects(BASE.CLO_SOT315_a, BASE.cloLevel))


def test_update_can_clear_description_and_outcomes(tmp_path):
    service = _service(tmp_path)
    service.create_course("t", "SOT315", "Môn", 3, description="Mô tả", outcomes=OUTCOMES)
    cleared = service.update_course("t", "SOT315", "Môn", 3, [], [], description="", outcomes=[])
    assert cleared["description"] == "" and cleared["outcomes"] == []
    saved = Graph().parse(service.ontology_path, format="xml")
    assert not list(saved.triples((None, BASE.cloText, None)))


def test_detail_after_reload_reads_from_ontology_not_stale_catalog(tmp_path):
    service = _service(tmp_path)
    service.create_course("t", "SOT315", "Môn", 3, description="Mô tả", outcomes=OUTCOMES)
    from backend.app.services.training_office_service import TrainingOfficeService
    fresh = TrainingOfficeService(service.ontology_path, tmp_path / "data", tmp_path / "artifacts")
    assert fresh.course_detail("SOT315")["outcomes"][0]["label"] == "a"
    # Chỉ mục cũ (thiếu trường mới) không được trả về thiếu mô tả
    import json
    rows = json.loads(service.course_catalog_path.read_text(encoding="utf-8"))
    for row in rows: row.pop("outcomes", None); row.pop("description", None)
    service.course_catalog_path.write_text(json.dumps(rows), encoding="utf-8")
    again = TrainingOfficeService(service.ontology_path, tmp_path / "data", tmp_path / "artifacts")
    assert again.course_detail("SOT315")["description"] == "Mô tả"


@pytest.mark.parametrize("kwargs,error", [
    ({"outcomes": "abc"}, "INVALID_OUTCOMES"),
    ({"outcomes": ["x"]}, "INVALID_OUTCOMES"),
    ({"outcomes": [{"text": "   ", "level": "Hiểu"}]}, "INVALID_OUTCOME_TEXT"),
    ({"outcomes": [{"text": "ok", "level": "Giỏi"}]}, "INVALID_OUTCOME_LEVEL"),
    ({"outcomes": [{"text": "x" * 1001}]}, "INVALID_OUTCOME_TEXT"),
    ({"outcomes": [{"text": "ok"}] * 21}, "TOO_MANY_OUTCOMES"),
    ({"description": "x" * 5001}, "INVALID_DESCRIPTION"),
    ({"description": "a\x00b"}, "INVALID_DESCRIPTION"),
])
def test_invalid_text_is_rejected_without_partial_write(tmp_path, kwargs, error):
    service = _service(tmp_path)
    before = service.ontology_path.read_bytes()
    with pytest.raises(ValueError, match=error):
        service.create_course("t", "SOT315", "Môn", 3, **kwargs)
    assert service.ontology_path.read_bytes() == before


def test_client_supplied_labels_are_ignored(tmp_path):
    service = _service(tmp_path)
    created = service.create_course("t", "SOT315", "Môn", 3, outcomes=[{"label": "z", "order": 9, "text": "A", "level": "Hiểu"}])
    assert created["outcomes"][0]["label"] == "a" and created["outcomes"][0]["order"] == 1


def test_ensure_schema_is_idempotent_and_valid(tmp_path):
    service = _service(tmp_path)
    assert service.ensure_course_text_schema("t") == 7
    assert service.ensure_course_text_schema("t") == 0
    saved = Graph().parse(service.ontology_path, format="xml")
    assert (BASE.CourseLearningOutcome, RDF.type, OWL.Class) in saved
    assert service.course_form_options()["clo_levels"][2] == "Hiểu"


def _client(tmp_path, monkeypatch, role="training_office"):
    from backend.app.app import app
    monkeypatch.setattr(app, "training_office_service", _service(tmp_path))
    monkeypatch.setattr(app, "reload_ontology_services", lambda background=True: None, raising=False)
    client = app.test_client()
    with client.session_transaction() as sess:
        sess["role"], sess["username"] = role, "tester"
    return client


def test_api_create_update_and_read_description_and_outcomes(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    body = {"course_code": "SOT315", "name": "Kỹ thuật lập trình", "credits": 3, "level": "Đại học", "unit_id": "KHOA_CNTT",
            "description": "Mô tả", "outcomes": OUTCOMES}
    from backend.app.app import app
    app.training_office_service.ensure_units("t")
    unit = app.training_office_service.unit_options()["top"][0]["id"]
    resp = client.post("/api/training-office/courses", json={**body, "unit_id": unit})
    assert resp.status_code == 201, resp.get_json()
    assert resp.get_json()["data"]["outcomes"][1]["level"] == "Đánh giá"

    got = client.get("/api/training-office/courses/SOT315").get_json()["data"]
    assert got["description"] == "Mô tả" and len(got["outcomes"]) == 2

    # PUT không gửi description/outcomes => giữ nguyên
    put = client.put("/api/training-office/courses/SOT315", json={"name": "Kỹ thuật lập trình", "credits": 3,
                                                                   "prerequisites": [], "corequisites": []})
    assert put.status_code == 200 and len(put.get_json()["data"]["outcomes"]) == 2
    # PUT gửi danh sách rỗng => xóa
    put = client.put("/api/training-office/courses/SOT315", json={"name": "Kỹ thuật lập trình", "credits": 3,
                                                                   "prerequisites": [], "corequisites": [], "outcomes": []})
    assert put.get_json()["data"]["outcomes"] == []


def test_api_rejects_bad_outcomes_with_error_code(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    from backend.app.app import app
    app.training_office_service.ensure_units("t")
    unit = app.training_office_service.unit_options()["top"][0]["id"]
    resp = client.post("/api/training-office/courses", json={
        "course_code": "SOT315", "name": "Môn", "credits": 3, "level": "Đại học", "unit_id": unit,
        "outcomes": [{"text": "ok", "level": "Giỏi"}]})
    assert resp.status_code == 400 and resp.get_json()["error"] == "INVALID_OUTCOME_LEVEL"


def test_api_form_options_expose_clo_levels(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    levels = client.get("/api/training-office/course-form-options").get_json()["data"]["clo_levels"]
    assert "Vận dụng" in levels and "Đánh giá" in levels
