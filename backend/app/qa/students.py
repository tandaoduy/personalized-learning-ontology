"""Nhận diện sinh viên trong câu hỏi của cố vấn: mã sinh viên, họ tên, lớp, "cả lớp".

Nguyên tắc:
- Chỉ tìm trong danh sách sinh viên thuộc các lớp cố vấn được phân công (`scope`). Tên của sinh viên ngoài phạm vi
  không bao giờ được so khớp, nên câu trả lời không thể lộ ra sinh viên lớp khác.
- Mã sinh viên ngoài phạm vi hoặc không tồn tại trả cùng một lỗi (`student_not_in_scope`), không cho biết mã đó có
  tồn tại hay không.
- Tên trùng nhiều sinh viên -> hỏi lại (kèm mã sinh viên), giống cách xử lý tên học phần mơ hồ.
- `masked_question`: câu hỏi đã thay phần nêu sinh viên bằng "sinh viên"; chỉ bản này được đưa cho bộ hiểu câu hỏi
  (và LLM nếu bật), nên tên/mã sinh viên không bao giờ rời khỏi máy chủ.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

PLACEHOLDER = "sinh viên"
_ID_PREFIX = r"(?:sv|mssv|ma sv|ma so|ma sinh vien|sinh vien|em|ban)"
_NAME_PREFIX = r"(?:em|ban|sinh vien|sv|cau)"
_ALL_CLASS = re.compile(r"\b(ca lop|lop toi|lop minh|lop cua toi|tat ca sinh vien|toan bo sinh vien|tat ca sv|tat ca cac em|"
                        r"moi sinh vien|cac sinh vien cua toi|sinh vien cua toi)\b")
_SPLIT = re.compile(r"\s*(?:,|;|\bva\b|\bvoi\b)\s*")


def fold(text: str) -> str:
    """Bỏ dấu, chữ thường, dấu câu thành khoảng trắng; GIỮ NGUYÊN độ dài để vị trí khớp trên bản này dùng được trên
    câu gốc (khác `understanding.normalize`, hàm đó gộp khoảng trắng)."""
    out = []
    for ch in text:
        low = ch.lower().replace("đ", "d")
        base = "".join(c for c in unicodedata.normalize("NFD", low) if unicodedata.category(c) != "Mn")
        base = base[:1] or " "
        out.append(base if (base.isalnum() or base == "_") else " ")
    return "".join(out)


def _words(text: str) -> str:
    return " ".join(fold(text).split())


def _pattern(words: str) -> str:
    return r"\b" + r"\s+".join(re.escape(w) for w in words.split()) + r"\b"


@dataclass(frozen=True)
class StudentRef:
    student_id: str
    name: str
    academic_class: str

    def to_dict(self) -> dict:
        return {"student_id": self.student_id, "name": self.name, "academic_class": self.academic_class}


@dataclass(frozen=True)
class StudentLink:
    students: tuple[StudentRef, ...] = ()                # sinh viên được nêu (theo thứ tự xuất hiện, không trùng)
    masked_question: str = ""
    problem: dict | None = None                          # cần hỏi lại: student_ambiguous | student_not_in_scope | class_ambiguous
    mentioned: bool = False                              # câu hỏi có nêu sinh viên/lớp hay không
    kinds: tuple[str, ...] = field(default=())           # id | name | class | all


class StudentLinker:
    def __init__(self, scope_students, roster_ids=()):
        """`scope_students`: hồ sơ sinh viên thuộc lớp của cố vấn. `roster_ids`: mã của mọi sinh viên (chỉ để nhận ra
        một con số là mã sinh viên, không dùng để trả lời)."""
        self.refs = [StudentRef(s.student_id, s.name or "", s.academic_class or "") for s in scope_students]
        self.by_id = {self._key(r.student_id): r for r in self.refs}
        self.roster = {self._key(i) for i in roster_ids} | set(self.by_id)
        self.by_name: dict[str, list[StudentRef]] = {}
        self.by_tail: dict[str, list[StudentRef]] = {}
        for r in self.refs:
            words = _words(r.name)
            if len(words.split()) >= 2:
                self.by_name.setdefault(words, []).append(r)
            parts = words.split()
            for n in (1, 2):
                if len(parts) > n:
                    tail = " ".join(parts[-n:])
                    if len(tail) >= 2 and not tail.isdigit():
                        self.by_tail.setdefault(tail, []).append(r)
        self.by_class: dict[str, list[StudentRef]] = {}
        for r in self.refs:
            if r.academic_class.strip():
                self.by_class.setdefault(_words(r.academic_class), []).append(r)

    @staticmethod
    def _key(student_id: str) -> str:
        """Như StudentDataService._normalize_student_id, thêm bỏ số 0 đầu để "SV1", "sv 001" là cùng một mã."""
        key = str(student_id or "").strip().lower().replace("sv", "").strip()
        return (key.lstrip("0") or "0") if key.isdigit() else key

    @staticmethod
    def _continues_list(question: str, start: int, spans) -> bool:
        """Số đứng ngay sau một sinh viên đã nhận ra, chỉ cách bởi dấu phẩy / "và" / "với" (xét trên câu gốc vì
        `fold` đã xóa dấu câu; "SV004 15 tín chỉ" không phải danh sách)."""
        for _, end, _, kind, _ in spans:
            if kind in ("id", "name") and end <= start and re.fullmatch(r"\s*(?:(?:,|;|và|với|va|voi)\s*)+", question[end:start].lower()):
                return True
        return False

    def link(self, question: str) -> StudentLink:
        folded = fold(question)
        spans: list[tuple[int, int, list[StudentRef], str, str]] = []    # start, end, refs, kind, text

        def free(start: int, end: int) -> bool:
            return all(end <= s or start >= e for s, e, *_ in spans)

        # 1) lớp: "lớp 65.CNTT-1", "65 CNTT 1"
        for key in sorted(self.by_class, key=len, reverse=True):
            for m in re.finditer(r"(?:\blop\s+)?" + _pattern(key), folded):
                if free(m.start(), m.end()):
                    spans.append((m.start(), m.end(), self.by_class[key], "class", question[m.start():m.end()]))
        # 2) "cả lớp", "sinh viên của tôi"
        for m in _ALL_CLASS.finditer(folded):
            if free(m.start(), m.end()):
                classes = sorted(self.by_class)
                if len(classes) > 1:
                    return StudentLink(masked_question=question, mentioned=True, problem={
                        "reason": "class_ambiguous", "classes": [self.by_class[c][0].academic_class for c in classes]})
                spans.append((m.start(), m.end(), list(self.refs), "all", question[m.start():m.end()]))
        # 3) họ tên đầy đủ (dài trước)
        for key in sorted(self.by_name, key=len, reverse=True):
            for m in re.finditer(_pattern(key), folded):
                if free(m.start(), m.end()):
                    spans.append((m.start(), m.end(), self.by_name[key], "name", question[m.start():m.end()]))
        # 4) mã sinh viên: có tiền tố ("SV001", "mssv 68130001", "em 001"), là số dài ≥ 6 chữ số, hoặc là số trong
        #    danh sách nối tiếp một sinh viên đã nhận ra ("sinh viên 01, 02 và 04")
        for m in re.finditer(r"\b(?:" + _ID_PREFIX + r"\s*)?(\d{1,10})\b", folded):
            digits, has_prefix = m.group(1), m.group(0) != m.group(1)
            if not has_prefix and self._continues_list(question, m.start(), spans):
                has_prefix = True
            if not free(m.start(), m.end()) or not (has_prefix or len(digits) >= 6):
                continue
            if has_prefix and re.fullmatch(r"(?:em|ban)\s*\d{1,2}", m.group(0)):
                continue                                  # "em 2 môn" không phải mã sinh viên
            key = self._key(digits)
            if key in self.by_id:
                spans.append((m.start(), m.end(), [self.by_id[key]], "id", question[m.start():m.end()]))
            elif key in self.roster or has_prefix and m.group(0).startswith(("sv", "mssv", "ma")):
                return StudentLink(masked_question=question, mentioned=True,
                                   problem={"reason": "student_not_in_scope", "mention": question[m.start():m.end()]})
        # 5) tên gọi ("em Hùng", "bạn Lan Anh"): chỉ sau từ xưng hô, tránh khớp nhầm từ thường
        for key in sorted(self.by_tail, key=len, reverse=True):
            for m in re.finditer(r"\b" + _NAME_PREFIX + r"\s+(" + _pattern(key) + r")", folded):
                if free(m.start(1), m.end(1)):
                    spans.append((m.start(), m.end(), self.by_tail[key], "name", question[m.start():m.end()]))

        # 6) "em Nguyễn Văn B" mà B không thuộc lớp phụ trách: không được bỏ qua rồi trả lời về sinh viên khác
        for m in re.finditer(r"\b" + _NAME_PREFIX + r"\s+(\S+)", folded):
            word = question[m.start(1):m.end(1)]
            if free(m.start(), m.end(1)) and word[:1].isupper() and word[:1].isalpha():
                return StudentLink(masked_question=question, mentioned=True,
                                   problem={"reason": "student_not_in_scope", "mention": question[m.start():m.end(1)]})
        if not spans:
            return StudentLink(masked_question=question)
        spans.sort(key=lambda item: item[0])
        for start, end, refs, kind, text in spans:
            if kind == "name" and len({r.student_id for r in refs}) > 1:
                return StudentLink(masked_question=question, mentioned=True, problem={
                    "reason": "student_ambiguous", "mention": text, "candidates": [r.to_dict() for r in refs[:10]]})
        students = tuple({r.student_id: r for _, _, refs, _, _ in spans for r in refs}.values())
        masked, last = [], 0
        for start, end, *_ in spans:
            masked.append(question[last:start] + PLACEHOLDER)
            last = end
        masked.append(question[last:])
        return StudentLink(students, "".join(masked), None, True, tuple(dict.fromkeys(k for _, _, _, k, _ in spans)))
