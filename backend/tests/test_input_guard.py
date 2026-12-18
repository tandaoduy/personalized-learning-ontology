import pytest

from backend.app.services.input_guard import find_sql_injection, normalize_text


@pytest.mark.parametrize("text", [
    "' OR '1'='1", "admin' --", "1; DROP TABLE students", "x UNION SELECT * FROM users",
    "a /* c */ b", "SELECT name FROM students", "1 OR 1=1", "'; delete from t", "sleep(5)",
])
def test_sql_is_rejected(text):
    assert find_sql_injection({"name": text}) == "name"


@pytest.mark.parametrize("text", [
    "Công nghệ thông tin", "Cử nhân (CNTT) - K65", "Toán rời rạc 1 & 2", "Nguyễn Văn A",
    "Học phần tự chọn; xem thêm", "Phản hồi: cần cập nhật, chọn lại", "IT_TrainingProgram",
])
def test_vietnamese_text_is_accepted(text):
    assert find_sql_injection({"name": text}) is None


def test_password_fields_and_nested_values():
    assert find_sql_injection({"password": "' OR 1=1 --"}) is None
    assert find_sql_injection({"items": [{"note": "1; drop table x"}]}) == "note"


def test_normalize_to_nfc_and_strip_controls():
    assert normalize_text("Tie\u0302\u0301ng\x00") == "Tiếng"
