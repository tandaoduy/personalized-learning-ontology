import json

import pytest
from werkzeug.security import check_password_hash

from backend.app.app import app
from backend.app.routes import admin_routes
from backend.app.services.admin_account_service import AdminAccountService

STUDENTS = [{"student_id": "SV001", "name": "An", "academic_class": "65.A"},
            {"student_id": "SV002", "name": "Bình", "academic_class": "65.A"}]


@pytest.fixture
def service(tmp_path):
    accounts = tmp_path / "accounts.json"
    accounts.write_text(json.dumps({"accounts": [
        {"username": "SV002", "password_hash": "x", "role": "student", "status": "approved"},
        {"username": "CV01", "password_hash": "x", "role": "advisor", "status": "approved"}]}), encoding="utf-8")
    return AdminAccountService(accounts, tmp_path / "audit.json")


def test_create_accounts_skips_existing_and_returns_password_once(service):
    result = service.create_student_accounts("admin", STUDENTS, "random")
    assert [c["username"] for c in result["created"]] == ["SV001"]
    assert result["skipped"] == [{"student_id": "SV002", "reason": "ACCOUNT_EXISTS"}]
    stored = {a["username"]: a for a in json.loads(service.accounts_path.read_text(encoding="utf-8"))["accounts"]}
    assert stored["SV001"]["role"] == "student" and stored["SV001"]["status"] == "approved"
    assert "password" not in stored["SV001"]
    assert check_password_hash(stored["SV001"]["password_hash"], result["created"][0]["password"])


def test_fixed_password_validated(service):
    with pytest.raises(ValueError, match="INVALID_PASSWORD"):
        service.create_student_accounts("admin", STUDENTS[:1], "fixed", "short")
    result = service.create_student_accounts("admin", STUDENTS[:1], "fixed", "ChungMatKhau1")
    assert result["created"][0]["password"] == "ChungMatKhau1"


def test_disable_unknown_account_and_bad_status(service):
    assert service.set_status("admin", "SV002", "disabled")["status"] == "disabled"
    with pytest.raises(ValueError, match="ACCOUNT_NOT_FOUND"):
        service.set_status("admin", "KHONGCO", "disabled")
    with pytest.raises(ValueError, match="INVALID_STATUS"):
        service.set_status("admin", "SV002", "deleted")


def test_overview_counts(service):
    summary = service.overview(STUDENTS)["summary"]
    assert summary == {"total": 2, "with_account": 1, "without_account": 1, "disabled": 0}


def _client(role, monkeypatch, service):
    monkeypatch.setattr(app, "admin_account_service", service)
    monkeypatch.setattr(admin_routes, "_students", lambda: STUDENTS)
    client = app.test_client()
    with client.session_transaction() as sess:
        sess["role"], sess["username"] = role, "tester"
    return client


def test_admin_api_creates_all_missing(monkeypatch, service):
    client = _client("admin", monkeypatch, service)
    body = client.post("/api/admin/student-accounts", json={"all_missing": True, "password_mode": "random"}).get_json()
    assert [c["username"] for c in body["data"]["created"]] == ["SV001"]
    assert client.get("/admin").status_code == 200


@pytest.mark.parametrize("role", ["student", "advisor", "training_office"])
def test_other_roles_cannot_use_admin(monkeypatch, service, role):
    client = _client(role, monkeypatch, service)
    assert client.get("/api/admin/student-accounts").status_code == 403
    assert client.post("/api/admin/student-accounts", json={"all_missing": True}).status_code == 403
    assert client.get("/admin").status_code == 302


def test_admin_cannot_reach_other_apis(monkeypatch, service):
    client = _client("admin", monkeypatch, service)
    assert client.get("/api/students").status_code == 403
    assert client.get("/api/advisor/risk-analysis/SV001").status_code == 403


def test_admin_can_manage_programs_but_other_roles_cannot(monkeypatch, service):
    admin = _client("admin", monkeypatch, service)
    assert admin.get("/api/training-office/programs").status_code == 200
    assert admin.get("/training-office/programs").status_code == 200
    for role in ("student", "advisor"):
        other = _client(role, monkeypatch, service)
        assert other.get("/api/training-office/programs").status_code == 403


def test_staff_accounts_create_list_and_lock(monkeypatch, service):
    client = _client("admin", monkeypatch, service)
    listed = client.get("/api/admin/staff-accounts/advisor").get_json()["data"]
    assert [a["username"] for a in listed["accounts"]] == ["CV01"]
    made = client.post("/api/admin/staff-accounts/training_office",
                       json={"username": "PDT01", "name": "Phòng ĐT", "password_mode": "random", "password": "BoQua12345"})
    assert made.status_code == 201 and made.get_json()["data"]["role"] == "training_office"
    assert made.get_json()["data"]["password"] == "123456789"  # luôn là mật khẩu mặc định, bỏ qua mật khẩu client gửi
    stored = {a["username"]: a for a in json.loads(service.accounts_path.read_text(encoding="utf-8"))["accounts"]}
    assert stored["PDT01"]["role"] == "training_office" and check_password_hash(stored["PDT01"]["password_hash"], "123456789")
    assert client.post("/api/admin/staff-accounts/advisor", json={"unit_id": "KhoaCNTT", "username": "pdt01", "name": "X"}).status_code == 409
    assert client.post("/api/admin/staff-accounts/admin", json={"username": "evil", "name": "X"}).status_code == 400
    assert client.put("/api/admin/student-accounts/CV01/status", json={"status": "disabled"}).status_code == 200


def test_admin_account_itself_is_untouchable(service):
    data = json.loads(service.accounts_path.read_text(encoding="utf-8"))
    data["accounts"].append({"username": "root", "password_hash": "x", "role": "admin", "status": "approved"})
    service.accounts_path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="ACCOUNT_NOT_FOUND"):
        service.set_status("admin", "root", "disabled")


def test_disabled_account_cannot_login(monkeypatch, tmp_path):
    from backend.app.routes import auth_routes
    from werkzeug.security import generate_password_hash
    path = tmp_path / "accounts.json"
    path.write_text(json.dumps({"accounts": [{"username": "SV009", "password_hash": generate_password_hash("Abcdefg1"),
                                              "role": "student", "status": "disabled"}]}), encoding="utf-8")
    monkeypatch.setattr(auth_routes, "ACCOUNTS_PATH", path)
    response = app.test_client().post("/api/auth/login", json={"username": "SV009", "password": "Abcdefg1"})
    assert response.status_code == 403 and "khóa" in response.get_json()["error"]


def test_students_use_raw_ids_from_source_file(tmp_path, monkeypatch):
    """Giữ nguyên mã trong file (không bỏ tiền tố SV); mã không có tiền tố vẫn hợp lệ."""
    path = tmp_path / "students.json"
    path.write_text(json.dumps([{"student_id": "SV001", "name": "A"}, {"student_id": "365", "name": "B"}]), encoding="utf-8")
    monkeypatch.setattr(app.student_data_service, "json_path", str(path))
    with app.test_request_context():
        ids = [s["student_id"] for s in admin_routes._students()]
    assert ids == ["SV001", "365"]


def test_admin_home_and_section_pages(monkeypatch, service):
    client = _client("admin", monkeypatch, service)
    for path in ("/admin", "/admin/students", "/admin/advisors", "/admin/training-office"):
        assert client.get(path).status_code == 200, path
    assert client.get("/admin/unknown").status_code == 404
    for role in ("student", "advisor", "training_office"):
        other = _client(role, monkeypatch, service)
        assert other.get("/admin/students").status_code == 302


def test_account_info_is_read_only_and_never_exposes_password(monkeypatch, service):
    client = _client("admin", monkeypatch, service)
    body = client.get("/api/admin/accounts/CV01").get_json()
    assert body["success"] and body["data"]["role"] == "advisor"
    assert "password" not in json.dumps(body).lower() and "hash" not in json.dumps(body).lower()
    assert client.get("/api/admin/accounts/KHONGCO").status_code == 404
    assert client.put("/api/admin/accounts/CV01", json={"password": "x"}).status_code in (404, 405)
    assert _client("advisor", monkeypatch, service).get("/api/admin/accounts/CV01").status_code == 403


def test_only_admin_can_create_accounts(monkeypatch, service):
    for role in ("student", "advisor", "training_office"):
        client = _client(role, monkeypatch, service)
        assert client.post("/api/admin/staff-accounts/advisor", json={"unit_id": "KhoaCNTT", "username": "CV99", "name": "X"}).status_code == 403
        assert client.post("/api/admin/student-accounts", json={"all_missing": True}).status_code == 403


def test_admin_adds_student_with_default_password(monkeypatch, service, tmp_path):
    from backend.app.services.student_data_service import StudentDataService
    source = tmp_path / "students.json"
    source.write_text(json.dumps([{"student_id": "SV001", "name": "An", "year_admitted": 2023, "major": "CNTT", "specialization": "Chưa chọn chuyên ngành",
                                   "study_goal": "đúng hạn", "total_credits_accumulated": 0, "gpa_accumulated": 0, "academic_class": "65.A",
                                   "current_semester": 1, "next_semester": 2, "passed_courses": {}, "course_grades": [], "failed_courses": [], "course_attempts": []}]), encoding="utf-8")
    students = StudentDataService(str(source), str(tmp_path / "students.csv"))
    monkeypatch.setattr(app, "student_data_service", students)
    client = _client("admin", monkeypatch, service)
    monkeypatch.setattr(admin_routes, "_students", lambda: [{"student_id": r["student_id"], "name": r["name"], "academic_class": r["academic_class"]}
                                                           for r in json.loads(source.read_text(encoding="utf-8"))])

    # Lớp phải do quản trị viên tạo trước ("Quản lý lớp hành chính"); lớp chưa tạo bị từ chối.
    unregistered = client.post("/api/admin/students", json={"student_id": "sv900", "name": "Chi", "academic_class": "66.B-1", "major": "Khoa học máy tính", "year_admitted": 2024})
    assert unregistered.status_code == 400 and unregistered.get_json()["error"] == "CLASS_NOT_FOUND"
    monkeypatch.setattr(app.training_office_service, "class_exists", lambda _students, code: code == "66.B-1")

    made = client.post("/api/admin/students", json={"student_id": "sv900", "name": "Chi", "academic_class": "66.B-1", "major": "Khoa học máy tính", "year_admitted": 2024})
    assert made.status_code == 201 and made.get_json()["data"]["password"] == "123456789"
    assert made.get_json()["data"]["cohort"] == 66
    record = [r for r in json.loads(source.read_text(encoding="utf-8")) if r["student_id"] == "SV900"][0]
    assert record["name"] == "Chi" and record["academic_class"] == "66.B-1"
    assert record["major"] == "Khoa học máy tính" and record["year_admitted"] == 2024
    stored = {a["username"]: a for a in json.loads(service.accounts_path.read_text(encoding="utf-8"))["accounts"]}
    assert stored["SV900"]["role"] == "student" and check_password_hash(stored["SV900"]["password_hash"], "123456789")

    assert client.post("/api/admin/students", json={"student_id": "SV900", "name": "Chi", "academic_class": "66.B-1", "major": "Khoa học máy tính", "year_admitted": 2024}).status_code == 409
    assert client.post("/api/admin/students", json={"student_id": "SV901", "name": "", "academic_class": "66.B-1", "major": "Khoa học máy tính", "year_admitted": 2024}).status_code == 400
    ok = {"student_id": "SV901", "name": "X", "academic_class": "66.B-1", "major": "Khoa học máy tính", "year_admitted": 2024}
    assert client.post("/api/admin/students", json={**ok, "major": "Ngành lạ"}).status_code == 400
    assert client.post("/api/admin/students", json={**ok, "year_admitted": 1990}).status_code == 400
    assert client.post("/api/admin/students", json={**ok, "year_admitted": "abc"}).status_code == 400
    assert client.post("/api/admin/students", json={"student_id": "SV901", "name": "X", "academic_class": "<x>"}).status_code == 400
    for role in ("student", "advisor", "training_office"):
        assert _client(role, monkeypatch, service).post("/api/admin/students", json={"student_id": "SV902", "name": "X", "academic_class": "66.B-1", "major": "Khoa học máy tính", "year_admitted": 2024}).status_code == 403


def test_new_account_code_and_name_are_validated(monkeypatch, service):
    client = _client("admin", monkeypatch, service)
    for bad_code in ("CV 01", "CV_01", "CV-01", "CV@1", "ab"):
        r = client.post("/api/admin/staff-accounts/advisor", json={"unit_id": "KhoaCNTT", "username": bad_code, "name": "Nguyễn Văn A"})
        assert r.status_code == 400 and r.get_json()["error"] == "INVALID_USERNAME", bad_code
    for bad_name in ("An <b>", "An_Binh", "An@", "   "):
        r = client.post("/api/admin/staff-accounts/advisor", json={"unit_id": "KhoaCNTT", "username": "CV77", "name": bad_name})
        assert r.status_code == 400 and r.get_json()["error"] == "INVALID_NAME", bad_name
    ok = client.post("/api/admin/staff-accounts/advisor", json={"unit_id": "KhoaCNTT", "username": "CV77", "name": "  Nguyễn   Thị  Ánh "})
    assert ok.status_code == 201 and ok.get_json()["data"]["name"] == "Nguyễn Thị Ánh"



def test_advisor_account_requires_valid_unit(monkeypatch, service):
    client = _client("admin", monkeypatch, service)
    r = client.post("/api/admin/staff-accounts/advisor", json={"username": "CV88", "name": "An"})
    assert r.status_code == 400 and r.get_json()["error"] == "UNIT_REQUIRED"
    for bad in ("KhoaCoKhi", "TrungTamTDTT", "Khong"):  # khoa trực thuộc trường, trung tâm, không tồn tại
        r = client.post("/api/admin/staff-accounts/advisor", json={"username": "CV88", "name": "An", "unit_id": bad})
        assert r.status_code == 400 and r.get_json()["error"] == "UNIT_NOT_FOUND", bad
    ok = client.post("/api/admin/staff-accounts/advisor", json={"username": "CV88", "name": "An", "unit_id": "KhoaCNTT"})
    assert ok.status_code == 201
    row = next(a for a in client.get("/api/admin/staff-accounts/advisor").get_json()["data"]["accounts"] if a["username"] == "CV88")
    assert row["unit"]["name"] == "Khoa Công nghệ Thông tin"
    assert client.get("/api/admin/accounts/CV88").get_json()["data"]["unit"]["id"] == "KhoaCNTT"
    # Phòng đào tạo không cần đơn vị
    assert client.post("/api/admin/staff-accounts/training_office", json={"username": "PDT88", "name": "An"}).status_code == 201
