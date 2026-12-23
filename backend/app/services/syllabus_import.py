"""Nhập mô tả học phần và CLO từ đề cương (dchp/dchp_summary.json) vào ontology, không suy diễn nội dung.

Quy tắc: nội dung chỉ được lấy nguyên văn từ đề cương (chỉ gộp xuống dòng do PDF ngắt dòng). Học phần được gắn với ontology
theo mã; không có mã khớp thì theo tên tiếng Việt khớp tuyệt đối (không phân biệt dấu/hoa thường) và duy nhất.
Mục trống trong đề cương thì để trống (không điền gì). Mức độ (Bloom) của CLO không có trong đề cương nên để trống.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

CLO_HEAD = re.compile(r"^\s*([A-Za-z])[\.\)]\s+(\S.*)$")
TERMINAL = (".", ";", ":", "!", "?", ")")
CLO_INTRO = re.compile(r"^\s*sau khi học xong", re.IGNORECASE)


def norm_name(text: str) -> str:
    text = unicodedata.normalize("NFD", (text or "").lower().replace("đ", "d"))
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", text)).strip()


def squash(text: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", text or "")).strip()


def parse_outcomes(raw: str) -> tuple[list[str], list[str]]:
    """Tách khối CLO thành danh sách câu. Trả về (các CLO, ghi chú sửa lỗi ngắt dòng của PDF).

    Dòng không bắt đầu bằng nhãn là phần nối tiếp của CLO trước. Mục có nhãn, bắt đầu bằng chữ thường VÀ mục trước chưa
    kết thúc câu (không có . ; : ! ? ) ở cuối) là nửa sau của câu bị PDF ngắt giữa chừng (ví dụ "b. chức của Đoàn…") nên
    được nối vào mục trước. Mục trước đã kết thúc bằng dấu câu thì đó là CLO riêng dù viết thường (ví dụ "b. giao tiếp…")."""
    items: list[str] = []
    notes: list[str] = []
    for line in (raw or "").splitlines():
        if not line.strip() or CLO_INTRO.match(line):
            continue
        head = CLO_HEAD.match(line)
        broken = bool(items) and head is not None and head.group(2)[0].islower() and not items[-1].rstrip().endswith(TERMINAL)
        if head and not broken:
            items.append(head.group(2).strip())
        elif head:
            notes.append(f"nối '{head.group(1)}. {head.group(2)[:30]}…' vào mục trước (PDF ngắt giữa câu)")
            items[-1] += " " + head.group(2).strip()
        elif items:
            items[-1] += " " + line.strip()
        else:
            notes.append("dòng đứng trước mục CLO đầu tiên bị bỏ: " + line.strip()[:40])
    return [squash(i) for i in items], notes


@dataclass
class PlanRow:
    source_code: str
    source_name: str
    target_code: str | None = None
    method: str = ""                       # code | name
    description: str | None = None         # None = đề cương để trống, không ghi
    outcomes: list[str] = field(default_factory=list)
    action: str = "import"                 # import | unchanged | skip
    reason: str = ""
    notes: list[str] = field(default_factory=list)


def build_plan(entries: list[dict], ontology: dict[str, dict]) -> list[PlanRow]:
    """`ontology`: {mã: {"name": ..., "name_en": ..., "description": str, "outcomes": [str]}} (hiện trạng ontology)."""
    by_name: dict[str, list[str]] = {}
    for code, row in ontology.items():
        by_name.setdefault(norm_name(row["name"]), []).append(code)
    plan: list[PlanRow] = []
    seen: dict[str, PlanRow] = {}
    for entry in entries:
        code = (entry.get("code") or "").strip().upper()
        row = PlanRow(code, entry.get("name_vi") or "")
        row.description = squash(entry.get("description")) or None
        row.outcomes, row.notes = parse_outcomes(entry.get("clo"))
        if code in ontology:
            row.target_code, row.method = code, "code"
        else:
            hits = by_name.get(norm_name(row.source_name), [])
            if len(hits) == 1:
                row.target_code, row.method = hits[0], "name"
                row.notes.append(f"mã đề cương '{code or '(trống)'}' không có trong ontology; khớp theo tên với {hits[0]}")
            else:
                row.action = "skip"
                row.reason = "không có mã trong ontology và " + ("tên khớp nhiều học phần: " + ",".join(hits) if hits else "không có học phần cùng tên")
        if row.action == "import" and not row.outcomes and row.description is None:
            row.action, row.reason = "skip", "đề cương không có nội dung để nhập"
        if row.action == "import":
            previous = seen.get(row.target_code)
            if previous is not None:
                same = (previous.description, previous.outcomes) == (row.description, row.outcomes)
                row.action, row.reason = "skip", ("trùng đề cương giống hệt " + previous.source_code) if same else "CONFLICT: hai đề cương khác nhau cho cùng một học phần"
            else:
                seen[row.target_code] = row
        plan.append(row)
    # Hai đề cương không cùng mã nhưng cùng khớp một học phần ontology theo tên/mã: đánh dấu mơ hồ.
    claimed = [r for r in plan if r.action == "import" and r.method == "code"]
    for row in plan:
        if row.action == "import" and row.method == "name" and any(c.target_code == row.target_code for c in claimed):
            row.action, row.reason = "skip", "học phần đã có đề cương khớp theo mã"
    for row in plan:
        if row.action != "import":
            continue
        current = ontology[row.target_code]
        same_desc = row.description is None or squash(current.get("description")) == row.description
        same_clo = not row.outcomes or [squash(o) for o in current.get("outcomes") or []] == row.outcomes
        if same_desc and same_clo:
            row.action, row.reason = "unchanged", "ontology đã có đúng nội dung này"
        elif (current.get("description") and row.description is not None and not same_desc) or \
             (current.get("outcomes") and row.outcomes and not same_clo):
            row.notes.append("ontology đã có nội dung KHÁC; giữ nguyên (không ghi đè); muốn đổi thì sửa tay trên giao diện")
            row.action, row.reason = "conflict", "ontology đã có nội dung khác"
    return plan
