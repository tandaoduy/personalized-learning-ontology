"""Kiểm thử tích hợp luồng gợi ý công khai qua Flask API."""

import pytest

from backend.app.app import app


def _advisor_with_class():
    """Một cố vấn có lớp được phân công cùng một sinh viên thuộc lớp đó (cố vấn chỉ làm việc trên lớp của mình)."""
    with app.app_context():
        rows = app.training_office_service.assignments()
    students = app.student_data_service.get_all_students()
    for row in rows:
        cls = str(row.get("academic_class") or "").strip()
        inside = [s for s in students if str(s.academic_class or "").strip() == cls]
        outside = [s for s in students if str(s.academic_class or "").strip() != cls]
        if row.get("advisor_username") and inside:
            return row["advisor_username"], inside[0], outside
    pytest.skip("Chưa có phân công lớp cho cố vấn nào")


@pytest.fixture(scope="module")
def advisor():
    return _advisor_with_class()


@pytest.fixture(scope="module")
def client(advisor):
    app.config.update(TESTING=True)
    client = app.test_client()
    with client.session_transaction() as session:
        session["role"] = "advisor"
        session["username"] = advisor[0]
        session["display_name"] = "Advisor Test"
    return client


@pytest.mark.integration
def test_recommendation_api_returns_a_plan_for_a_real_student(client, advisor, caplog):
    """Luồng phải đi qua service, RecommendationEngine.get_recommendation và API."""
    engine = app.recommendation_engine
    assert engine is not None
    assert engine.course_data

    student_id = advisor[1].student_id
    with caplog.at_level("INFO"):
        response = client.post(
            "/api/recommendations",
            json={"student_id": student_id, "seed_offset": 0},
        )

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["success"] is True

    result = payload["data"]
    assert result["student_id"] == student_id
    assert result["total_recommended_count"] == len(result["recommended_courses"])
    assert result["total_recommended_credits"] == sum(
        course["credits"] for course in result["recommended_courses"]
    )
    assert result["total_recommended_credits"] <= app.config["REGISTER_MAX_CREDITS"]
    messages = "\n".join(record.getMessage() for record in caplog.records)
    assert student_id not in messages
    assert "student_id" not in messages


@pytest.mark.integration
def test_recommendation_api_rejects_missing_student_id(client):
    response = client.post("/api/recommendations", json={})

    assert response.status_code == 400
    assert response.get_json()["success"] is False


@pytest.mark.integration
def test_recommendation_api_rejects_student_outside_advisor_classes(client, advisor):
    outside = advisor[2]
    if not outside:
        pytest.skip("Mọi sinh viên đều thuộc lớp của cố vấn này")
    response = client.post("/api/recommendations", json={"student_id": outside[0].student_id, "seed_offset": 0})

    assert response.status_code == 403
    assert response.get_json()["success"] is False
