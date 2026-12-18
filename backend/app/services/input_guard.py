"""Chặn mã SQL và chuẩn hóa UTF-8 cho mọi dữ liệu người dùng gửi lên.

Đây là lớp phòng thủ bổ sung. Dữ liệu vẫn phải được truyền qua tham số/biến ràng buộc khi truy vấn.
Mẫu nhận diện bám sát cấu trúc câu lệnh SQL để không chặn nhầm văn bản tiếng Việt thông thường.
"""

from __future__ import annotations

import re
import unicodedata

# Khóa chứa mật khẩu: không kiểm tra/chuẩn hóa (mật khẩu có thể có ký tự đặc biệt).
_SECRET_KEY = re.compile(r"pass|pwd|secret|token", re.IGNORECASE)

_CONTROL_CHARS = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd\u200b-\u200f\u2028\u2029\ufeff]")

_SQL_PATTERNS = [re.compile(p, re.IGNORECASE | re.DOTALL) for p in (
    r"\bunion\b\s+(?:all\s+)?\bselect\b",
    r"\b(?:select|delete)\b[^\n]{0,80}\bfrom\b",
    r"\binsert\s+into\b",
    r"\bupdate\b[^\n]{0,60}\bset\b",
    r"\b(?:drop|alter|truncate|create)\s+(?:table|database|schema|view|index|user)\b",
    r"\b(?:exec|execute)\b\s*(?:\(|xp_|sp_)",
    r";\s*(?:select|insert|update|delete|drop|alter|truncate|exec|execute|create|shutdown)\b",
    r"(?:'|\")\s*(?:or|and)\s+[\w'\"]+\s*(?:=|like)\s*[\w'\"]+",
    r"\b(?:or|and)\b\s+\d+\s*=\s*\d+",
    r"(?:'|\")\s*;",
    r"/\*.*?\*/",
    r"--\s*$",
    r"(?:'|\")\s*--",
    r"\b(?:sleep|benchmark|pg_sleep)\s*\(",
    r"\bwaitfor\s+delay\b",
    r"\binformation_schema\b|\bxp_cmdshell\b|\bsqlite_master\b",
)]


def normalize_text(text: str) -> str:
    """Đưa chuỗi về UTF-8 dạng NFC và bỏ ký tự điều khiển/ký tự lỗi."""
    return _CONTROL_CHARS.sub("", unicodedata.normalize("NFC", text))


def looks_like_sql(text: str) -> bool:
    return any(pattern.search(text) for pattern in _SQL_PATTERNS)


def find_sql_injection(payload, key: str = "") -> str | None:
    """Trả về khóa của trường đầu tiên chứa mã SQL, hoặc None nếu sạch."""
    if isinstance(payload, str):
        if _SECRET_KEY.search(key):
            return None
        return key or "(giá trị)" if looks_like_sql(normalize_text(payload)) else None
    if isinstance(payload, dict):
        for k, v in payload.items():
            found = find_sql_injection(v, str(k))
            if found:
                return found
    elif isinstance(payload, (list, tuple)):
        for item in payload:
            found = find_sql_injection(item, key)
            if found:
                return found
    return None
