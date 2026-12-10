from rdflib import Graph, Literal, Namespace, RDF

from backend.app.services.training_office_service import TrainingOfficeService


BASE = Namespace("http://www.semanticweb.org/henrydao/ontologies/2025/7/TrainingProgramOntology#")


def _service(tmp_path):
    ontology = tmp_path / "ontology.rdf"
    graph = Graph()
    graph.add((BASE.EXIST101, RDF.type, BASE.Course))
    graph.add((BASE.EXIST101, BASE.courseCode, Literal("EXIST101")))
    graph.add((BASE.EXIST101, BASE.courseName, Literal("Existing course")))
    graph.add((BASE.EXIST101, BASE.credit, Literal(3)))
    graph.add((BASE.CNTT, RDF.type, BASE.Major))
    graph.add((BASE.Semester1, RDF.type, BASE.Semester))
    graph.add((BASE.Semester7, RDF.type, BASE.Semester))
    graph.serialize(ontology, format="xml")
    return TrainingOfficeService(ontology, tmp_path / "data", tmp_path / "artifacts")


def test_create_course_persists_an_independent_course_and_catalog_entry(tmp_path):
    service = _service(tmp_path)

    created = service.create_course("training.office", "int701", "Chuyên đề AI", 3)

    assert created["code"] == "INT701"
    assert created["credits"] == 3.0
    assert created["prerequisites"] == []
    assert any(row["code"] == "INT701" for row in service.list_courses())
    saved = Graph().parse(service.ontology_path, format="xml")
    assert (BASE.INT701, RDF.type, BASE.Course) in saved
    assert (BASE.INT701, BASE.courseCode, Literal("INT701")) in saved


def test_create_course_rejects_duplicate_and_invalid_code(tmp_path):
    service = _service(tmp_path)

    try:
        service.create_course("training.office", "EXIST101", "Duplicate", 3)
    except ValueError as exc:
        assert str(exc) == "COURSE_ALREADY_EXISTS"
    else:
        raise AssertionError("Duplicate course code must be rejected")

    try:
        service.create_course("training.office", "bad code", "Invalid", 3)
    except ValueError as exc:
        assert str(exc) == "INVALID_COURSE_CODE"
    else:
        raise AssertionError("Invalid course code must be rejected")


def test_units_are_seeded_idempotently_and_form_a_two_level_tree(tmp_path):
    service = _service(tmp_path)
    assert service.ensure_units("tester") > 0
    assert service.ensure_units("tester") == 0
    options = service.unit_options()
    top = {row["name"]: row for row in options["top"]}
    assert len(options["top"]) == 9 and "Trường Kỹ thuật và Công nghệ" in top and "Khoa Công nghệ Thông tin" in top
    assert top["Khoa Công nghệ Thông tin"]["has_children"] is False
    school = top["Trường Kỹ thuật và Công nghệ"]
    names = {row["name"] for row in options["children"][school["id"]]}
    assert {"Bộ môn Toán", "Bộ môn Vật lý", "Khoa Cơ khí", "Khoa Điện và Điện tử"} <= names
    assert {row["name"] for row in options["children"][top["Khoa Khoa học Xã hội và Nhân văn"]["id"]]} == {
        "Bộ môn Lý luận chính trị", "Bộ môn Khoa học xã hội và nhân văn", "Khoa học xã hội và nhân văn"}
    assert "Trung tâm Thể dục và Thể thao" in top


def test_create_course_with_full_metadata_and_relations(tmp_path):
    service = _service(tmp_path)
    service.ensure_units("tester")
    math = next(row for row in service.unit_options()["children"]["TruongKTCN"] if row["name"] == "Bộ môn Toán")
    service.create_course("pdt", "MAT327", "Toán 1", 3, name_en="Mathematics 1", level="Đại học", unit_id=math["id"])

    created = service.create_course("pdt", "mat328", "Toán 2", 2, name_en="Mathematics 2", level="Đại học",
                                    unit_id=math["id"], prerequisites=["MAT327"], corequisites=["EXIST101"])
    assert created["name_en"] == "Mathematics 2" and created["level"] == "Đại học"
    assert created["unit"]["path"] == "Bộ môn Toán - Trường Kỹ thuật và Công nghệ"
    assert created["prerequisites"] == ["MAT327"] and created["corequisites"] == ["EXIST101"]
    assert service.course_detail("EXIST101")["corequisites"] == ["MAT328"]  # song hành đối xứng


def test_create_course_validates_level_unit_and_relations(tmp_path):
    service = _service(tmp_path)
    service.ensure_units("tester")
    import pytest
    with pytest.raises(ValueError, match="INVALID_LEVEL"):
        service.create_course("pdt", "AAA111", "A", 3, level="Tiến sĩ", unit_id="KhoaCNTT")
    with pytest.raises(ValueError, match="UNIT_NOT_FOUND"):
        service.create_course("pdt", "AAA111", "A", 3, level="Đại học", unit_id="NoSuchUnit")
    with pytest.raises(ValueError, match="UNIT_SUBUNIT_REQUIRED"):  # trường phải chọn tiếp khoa/bộ môn
        service.create_course("pdt", "AAA111", "A", 3, level="Đại học", unit_id="TruongKTCN")
    with pytest.raises(ValueError, match="COURSE_NOT_FOUND"):
        service.create_course("pdt", "AAA111", "A", 3, level="Đại học", unit_id="KhoaCNTT", prerequisites=["NOPE999"])
    with pytest.raises(ValueError, match="RELATION_CONFLICT"):
        service.create_course("pdt", "AAA111", "A", 3, level="Đại học", unit_id="KhoaCNTT", prerequisites=["EXIST101"], corequisites=["EXIST101"])
    assert not any(row["code"] == "AAA111" for row in service.list_courses())


def test_update_course_can_change_metadata_without_touching_unset_fields(tmp_path):
    service = _service(tmp_path)
    service.ensure_units("tester")
    service.create_course("pdt", "AAA222", "A", 3, name_en="A en", level="Đại học", unit_id="KhoaCNTT")
    updated = service.update_course("pdt", "AAA222", "A2", 3, [], [])  # không gửi name_en/level/unit_id
    assert updated["name_en"] == "A en" and updated["level"] == "Đại học" and updated["unit"]["id"] == "KhoaCNTT"
    updated = service.update_course("pdt", "AAA222", "A2", 3, [], [], level="Cao đẳng", unit_id="KhoaDuLich")
    assert updated["level"] == "Cao đẳng" and updated["unit"]["name"] == "Khoa Du lịch" and updated["name_en"] == "A en"


def test_create_course_route_requires_level_and_unit_and_saves_metadata(tmp_path, monkeypatch):
    from backend.app.app import app
    service = _service(tmp_path)
    service.ensure_units("tester")
    monkeypatch.setattr(app, "training_office_service", service)
    monkeypatch.setattr(app, "reload_ontology_services", lambda **kw: None)
    client = app.test_client()
    with client.session_transaction() as sess:
        sess["role"], sess["username"] = "training_office", "pdt"
    base = {"course_code": "MAT328", "name": "Toán 2", "name_en": "Mathematics 2", "credits": 2}

    assert client.post("/api/training-office/courses", json={**base, "unit_id": "KhoaCNTT"}).get_json()["error"] == "LEVEL_REQUIRED"
    assert client.post("/api/training-office/courses", json={**base, "level": "Đại học"}).get_json()["error"] == "UNIT_REQUIRED"
    assert client.post("/api/training-office/courses", json={**base, "level": "Đại học", "unit_id": "TruongKTCN"}).get_json()["error"] == "UNIT_SUBUNIT_REQUIRED"

    ok = client.post("/api/training-office/courses", json={**base, "level": "Đại học", "unit_id": "BoMonToan", "prerequisites": ["EXIST101"]})
    assert ok.status_code == 201
    data = ok.get_json()["data"]
    assert data["unit"]["path"] == "Bộ môn Toán - Trường Kỹ thuật và Công nghệ" and data["prerequisites"] == ["EXIST101"]
    options = client.get("/api/training-office/course-form-options").get_json()["data"]
    assert options["levels"] == ["Đại học", "Sau đại học", "Cao đẳng", "Vừa học vừa làm"] and len(options["units"]["top"]) == 9
    advisor = app.test_client()
    with advisor.session_transaction() as sess:
        sess["role"], sess["username"] = "advisor", "cv"
    assert advisor.post("/api/training-office/courses", json={**base, "level": "Đại học", "unit_id": "BoMonToan"}).status_code == 403
