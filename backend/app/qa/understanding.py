"""Lớp hiểu câu hỏi: câu hỏi tiếng Việt -> (ý định, thực thể, tham số). KHÔNG trả lời nội dung học vụ.

Nguyên tắc: bộ phân tích chỉ *hiểu* câu hỏi. Mã học phần chỉ được chấp nhận khi `EntityLinker` tìm thấy nó trong
ontology (engine.course_data); LLM (nếu dùng) chỉ trả về cụm từ thô nằm trong câu hỏi, không bao giờ tự trả mã học phần.
"""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from typing import Callable

from backend.app.services.recommendation.constants import EQUIVALENT_COURSES

COURSE_INFO, IMPACT, GRAD_GAP, SUBSTITUTE = "COURSE_INFO", "IMPACT", "GRAD_GAP", "SUBSTITUTE"
ACCELERATE, WHY_PLAN, PLAN_REQUEST, UNKNOWN = "ACCELERATE", "WHY_PLAN", "PLAN_REQUEST", "UNKNOWN"
FAILED_COURSES, PROGRAM_INFO, GRADE = "FAILED_COURSES", "PROGRAM_INFO", "GRADE"
INTENTS = (COURSE_INFO, IMPACT, GRAD_GAP, SUBSTITUTE, ACCELERATE, WHY_PLAN, PLAN_REQUEST, FAILED_COURSES, PROGRAM_INFO, GRADE)
NEEDS_COURSE = frozenset({COURSE_INFO, IMPACT, SUBSTITUTE, GRADE})      # GRADE: trừ khi hỏi GPA / cả bảng điểm (`missing_course`)
# Ý định trả lời theo hồ sơ của một sinh viên (cố vấn phải nêu sinh viên nào); COURSE_INFO không cần.
NEEDS_STUDENT = frozenset({IMPACT, GRAD_GAP, SUBSTITUTE, ACCELERATE, WHY_PLAN, PLAN_REQUEST, FAILED_COURSES, GRADE})
INFO_FIELDS = ("name", "credits", "prerequisites", "corequisites", "description", "outcomes")


def normalize(text: str) -> str:
    """Hạ chữ thường, bỏ dấu tiếng Việt (đ -> d), gộp khoảng trắng; dùng để so khớp không phân biệt dấu."""
    text = unicodedata.normalize("NFD", text.lower().replace("đ", "d"))
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", text)).strip()


def accented_words(text: str) -> tuple[str, ...]:
    """Các từ còn nguyên dấu, cùng thứ tự với `normalize(text).split()`. Dấu dồn về cuối từ để hai kiểu đặt dấu
    ("hoá"/"hóa") là một."""
    words = re.sub(r"[^\w\s]", " ", unicodedata.normalize("NFC", text.lower())).split()
    out = []
    for word in words:
        chars = unicodedata.normalize("NFD", word)
        marks = sorted(ch for ch in chars if unicodedata.category(ch) == "Mn")
        out.append("".join(ch for ch in chars if unicodedata.category(ch) != "Mn") + "".join(marks))
    return tuple(out)


@dataclass(frozen=True)
class LinkedMention:
    text: str
    code: str | None                       # None = chưa xác định được
    candidates: tuple[str, ...] = ()       # >1 phần tử khi mơ hồ
    method: str = "name"                   # code | name | alias | abbrev | fuzzy | context
    score: float = 1.0                     # độ tin cậy (chỉ < 1 với fuzzy)

    @property
    def ambiguous(self) -> bool:
        return self.code is None and len(self.candidates) > 1

    @property
    def uncertain(self) -> bool:
        """Có đúng một ứng viên nhưng độ tin cậy thấp: phải hỏi lại "có phải môn X không?"."""
        return self.code is None and len(self.candidates) == 1


@dataclass(frozen=True)
class ParsedIntent:
    intent: str
    mentions: tuple[LinkedMention, ...] = ()
    fields: tuple[str, ...] = ()           # COURSE_INFO: trường được hỏi
    params: dict = field(default_factory=dict)
    clause: str = ""

    @property
    def course_codes(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(m.code for m in self.mentions if m.code))


@dataclass(frozen=True)
class ParsedQuestion:
    question: str
    intents: tuple[ParsedIntent, ...]
    parser: str                            # rules | llm | rules(fallback)

    @property
    def primary(self) -> ParsedIntent:
        return self.intents[0]


@dataclass
class QAContext:
    """Ngữ cảnh hội thoại để hiểu "môn đó", "kế hoạch vừa rồi" và câu hỏi tiếp lược bỏ tên môn hoặc ý hỏi."""
    last_codes: tuple[str, ...] = ()
    last_run_id: str | None = None
    last_intent: str | None = None         # ý định cần học phần của lượt trước ("Còn môn X thì sao?" hỏi lại ý này)
    last_fields: tuple[str, ...] = ()


DEFAULT_ALIASES_PATH = Path(__file__).resolve().parents[3] / "knowledge" / "aliases" / "course_aliases.json"
_PAREN = re.compile(r"\([^)]*\)")
_CONNECTIVES = frozenset({"va"})


def base_name(name: str) -> str:
    """Tên bỏ phần trong ngoặc ("Thị giác máy tính (LT+TH)" -> "thị giác máy tính"), đã chuẩn hoá."""
    return normalize(_PAREN.sub(" ", name or ""))


def initials(name: str) -> set[str]:
    """Chữ viết tắt theo chữ cái đầu của tên (đã bỏ phần ngoặc): "Cơ sở dữ liệu" -> {"csdl"};
    "Cấu trúc dữ liệu và giải thuật" -> {"ctdlvgt", "ctdlgt"}. Số giữ nguyên ("Web 2" -> "...w2")."""
    words = base_name(name).split()

    def build(ws):
        return "".join(w if w.isdigit() else w[0] for w in ws)

    out = {build(words), build([w for w in words if w not in _CONNECTIVES])}
    return {a for a in out if len(a) >= 3 and len(words) >= 2}


def load_aliases(path: Path | str | None = DEFAULT_ALIASES_PATH) -> list[dict]:
    """Danh sách tên gọi tắt do người soạn (cố vấn duyệt): [{"alias", "course_name", "case_sensitive"?}]."""
    if not path or not Path(path).exists():
        return []
    return list(json.loads(Path(path).read_text(encoding="utf-8")).get("aliases") or [])


class EntityLinker:
    """Gán cụm từ trong câu hỏi cho học phần trong ontology. Không bao giờ trả mã không có trong ontology.

    Thứ tự: mã học phần -> tên đầy đủ / tên bỏ ngoặc -> tên gọi tắt (file `knowledge/aliases`) và viết tắt chữ cái đầu
    (sinh từ tên trong ontology) -> nếu vẫn không thấy gì: so khớp gần đúng (sai chính tả) có ngưỡng.
    Trùng nhiều mã thì ưu tiên CTĐT của sinh viên; vẫn trùng, hoặc khớp gần đúng với độ tin cậy thấp, thì `code=None`
    kèm `candidates` để hỏi lại, không chọn bừa."""

    CODE_RE = re.compile(r"\b(?:[a-z]{2,4}\d{3,4}|\d{4,8})\b")
    FUZZY_ACCEPT = 0.90          # >= : nhận luôn (nếu không có ứng viên khác sát điểm)
    FUZZY_ASK = 0.80             # [ASK, ACCEPT) : hỏi lại "có phải môn X không?"
    FUZZY_MARGIN = 0.03          # ứng viên khác cách điểm cao nhất < MARGIN thì coi là mơ hồ
    FUZZY_MIN_LEN = 8

    def __init__(self, course_data: dict, scope: frozenset | None = None, aliases: list[dict] | None = None):
        self.codes = {c.upper() for c in course_data}
        self.scope = scope or frozenset()
        self.by_name: dict[str, set[str]] = {}
        self.method: dict[str, str] = {}
        self.case_sensitive: dict[str, set[str]] = {}       # viết tắt chỉ nhận khi viết HOA (vd. "AI")

        def put(key: str, code: str, method: str) -> None:
            if len(key) < 2:
                return
            self.by_name.setdefault(key, set()).add(code)
            if self.method.get(key) not in ("name",):           # tên thật được ưu tiên ghi nhãn hơn viết tắt
                self.method[key] = method

        # Tên còn dấu của từng mã, để tách các tên chỉ khác nhau ở dấu ("Kinh tế vi mô" / "Kinh tế vĩ mô")
        self._accented: dict[str, set[tuple[str, ...]]] = {
            code.upper(): {accented_words(n) for n in (data.get("name") or "", _PAREN.sub(" ", data.get("name") or ""))}
            for code, data in course_data.items()}
        by_base: dict[str, set[str]] = {}
        for code, data in course_data.items():
            code = code.upper()
            for name in (data.get("name"), data.get("name_en")):
                key = normalize(name or "")
                if len(key) >= 4:
                    put(key, code, "name")
                by_base.setdefault(base_name(name or ""), set()).add(code)
        full_names = set(self.by_name)
        for key, codes in by_base.items():
            # Tên bỏ ngoặc ("Thị giác máy tính" cho "Thị giác máy tính (LT+TH)"); nếu trùng đúng tên đầy đủ của môn khác
            # thì tên đầy đủ thắng ("Công nghệ phần mềm" là SOT349, không phải "Công nghệ phần mềm (LT+TH)").
            if len(key) >= 4 and key not in full_names:
                for code in codes:
                    put(key, code, "name")
        vocabulary = {w for key in list(self.by_name) for w in key.split()}
        for code, data in course_data.items():
            for abbr in initials(data.get("name") or ""):
                # Viết tắt có nguyên âm mà trùng một từ thật trong tên môn (có thể là từ tiếng Việt) thì bỏ;
                # không có nguyên âm (csdl, mmt) thì chắc chắn không phải từ tiếng Việt.
                if not (abbr in vocabulary and re.search(r"[aeiouy]", abbr)):
                    put(abbr, code.upper(), "abbrev")
        for entry in load_aliases() if aliases is None else aliases:
            codes = by_base.get(base_name(entry.get("course_name", ""))) or set()
            alias = entry.get("alias", "")
            for code in codes:
                if entry.get("case_sensitive"):
                    self.case_sensitive.setdefault(alias, set()).add(code)
                else:
                    put(normalize(alias), code, "alias")
        self._names_by_length = sorted(self.by_name, key=len, reverse=True)
        # Tên (thật) của mọi học phần trong danh mục, để hiểu tên gọi thiếu ("môn an toàn"). Sinh viên được tìm hiểu cả
        # học phần ngoài CTĐT; môn thuộc CTĐT của sinh viên được xếp trước khi hỏi lại.
        self._catalog_names: list[tuple[str, frozenset]] = [
            (f" {key} ", frozenset(self.by_name[key])) for key, method in self.method.items() if method == "name"]
        self._fuzzy_keys: dict[int, list[str]] = {}
        for key, method in self.method.items():
            if method == "name" and len(key) >= self.FUZZY_MIN_LEN and len(key.split()) >= 2:
                self._fuzzy_keys.setdefault(len(key.split()), []).append(key)

    def _resolve(self, codes) -> tuple[str | None, tuple[str, ...]]:
        codes = sorted(codes)
        if len(codes) > 1 and self.scope:
            codes = [c for c in codes if c in self.scope] or codes
        return (codes[0] if len(codes) == 1 else None), tuple(codes)

    def _by_accents(self, codes: set[str], words: tuple[str, ...]) -> set[str]:
        """Người hỏi gõ đủ dấu đúng tên của một số ứng viên thì chỉ giữ các môn đó; gõ không dấu thì giữ nguyên."""
        return {c for c in codes if words in self._accented[c]} or codes

    def link(self, text: str, original: str | None = None) -> tuple[LinkedMention, ...]:
        """`original`: cùng câu đó nhưng còn dấu, khi `text` là mệnh đề đã chuẩn hoá."""
        norm = normalize(text)
        words = accented_words(original or text)
        taken: list[tuple[int, int]] = []
        found: list[tuple[int, LinkedMention]] = []

        def free(a, b):
            return all(b <= s or a >= e for s, e in taken)

        for m in self.CODE_RE.finditer(norm):                # mã chữ+số (INS326) hoặc chỉ gồm số (85097)
            code = m.group().upper()
            code = EQUIVALENT_COURSES.get(code, code)        # mã phụ có trong ontology (SOT348) -> mã chính (INT6900)
            if code in self.codes and free(m.start(), m.end()):
                taken.append((m.start(), m.end()))
                found.append((m.start(), LinkedMention(m.group().upper(), code, (code,), "code")))
        for name in self._names_by_length:          # dài trước: "Lập trình hướng đối tượng" thắng "Lập trình"
            for m in re.finditer(r"(?<!\w)" + re.escape(name) + r"(?!\w)", norm):
                if not free(m.start(), m.end()):
                    continue
                taken.append((m.start(), m.end()))
                first = norm.count(" ", 0, m.start())
                named = self._by_accents(self.by_name[name], words[first:first + len(name.split())])
                code, codes = self._resolve(named)
                mention = LinkedMention(name, code, codes, self.method.get(name, "name"))
                if code is None and len(codes) > 1:
                    # "Giáo dục thể chất (aTekwondo)": phần đầu khớp nhiều môn; thử tên đầy đủ (có ngoặc, sai chính tả nhẹ)
                    # của riêng các môn đó, chỉ nhận khi chọn ra đúng một môn với độ tin cậy cao.
                    refined = self._fuzzy(norm[m.start():], restrict=frozenset(codes))
                    if refined and refined[1].code:
                        mention = refined[1]
                found.append((m.start(), mention))
        for alias, alias_codes in self.case_sensitive.items():
            for m in re.finditer(r"(?<!\w)" + re.escape(alias) + r"(?!\w)", text):
                start = len(normalize(text[:m.start()] + "x")) - 1        # vị trí tương ứng trên văn bản chuẩn hoá
                end = start + len(normalize(alias))
                if not free(start, end):
                    continue
                taken.append((start, end))
                code, codes = self._resolve(alias_codes)
                found.append((start, LinkedMention(alias, code, codes, "alias")))
        if not found:
            fuzzy = self._fuzzy(norm)
            if fuzzy:
                found.append(fuzzy)
        if not found:
            partial = self._partial(norm)
            if partial:
                found.append(partial)
        return tuple(mention for _, mention in sorted(found, key=lambda item: item[0]))

    _PARTIAL_LEAD = re.compile(r"\b(?:mon|hoc phan)\s+")
    # Từ đứng ngay sau "môn" mà không phải tên môn ("môn này", "môn nào", "môn học", "môn tự chọn", "môn rớt"…).
    _PARTIAL_STOP = frozenset("nay do nao gi tren ay khac hoc phan vua truoc sau tiep con da bi chua co duoc nhu nhung cac "
                              "moi la thi va tu bat rot no nen can cua em toi minh ma dang sap de ve".split())
    # Sau tên gọi thiếu phải là từ hỏi/từ nối hoặc hết câu; còn chữ khác ("kỹ thuật chế tạo tên lửa") nghĩa là người hỏi
    # gọi một tên dài hơn mà ontology không có -> không đoán.
    _PARTIAL_END = _PARTIAL_STOP | frozenset("vay khong sao the bao may a nhi ha nhe oi hay o ky ki tin tien song mo noi "
                                             "chuan ra gom nhieu kho nang ah nha".split())
    PARTIAL_MAX_WORDS = 6
    _PARTIAL_VERB_HOC = frozenset("gi ve nhung nhu".split())     # "học gì/về/những gì/như thế nào"

    def _partial(self, norm: str) -> tuple[int, LinkedMention] | None:
        """Tên gọi thiếu sau chữ "môn"/"học phần" ("môn an toàn"): cụm từ dài nhất là một đoạn liền trong tên học phần của
        danh mục (một từ: phải là chữ đầu tên). Ứng viên thuộc CTĐT của sinh viên đứng trước. Không bao giờ tự chọn:
        nhiều môn -> hỏi chọn môn nào; một môn -> hỏi xác nhận. Chỉ chạy khi không tìm thấy học phần bằng mọi cách khác."""
        for lead in self._PARTIAL_LEAD.finditer(norm):
            tokens = norm[lead.end():].split()[:self.PARTIAL_MAX_WORDS + 1]
            # "đó/đồ" cùng bỏ dấu thành "do": "môn đó" là đại từ, nhưng "môn đồ án" là tên gọi thiếu ("Đồ án …")
            if not tokens or (tokens[0] in self._PARTIAL_STOP and not (
                    len(tokens) > 1 and any(name.startswith(f" {tokens[0]} {tokens[1]} ") for name, _ in self._catalog_names))):
                continue
            best: tuple[str, frozenset] | None = None
            shorter: tuple[str, frozenset] | None = None
            for k in range(1, min(len(tokens), self.PARTIAL_MAX_WORDS) + 1):
                phrase = " ".join(tokens[:k])
                hits = [(name, cs) for name, cs in self._catalog_names if f" {phrase} " in name]
                if not hits:
                    break
                if k == 1:
                    # một từ thì phải là chữ đầu của tên môn ("môn toán" -> Toán 1), tránh khớp tên người/từ thường
                    # vào giữa tên môn ("Dương Văn Nam" không phải "… (Đường lối quốc phòng …)")
                    hits = [(name, cs) for name, cs in hits if name.startswith(f" {phrase} ")]
                    if not hits:
                        continue
                shorter, best = best, (phrase, frozenset(c for _, cs in hits for c in cs))
            k_best = len(best[0].split()) if best else 0
            if best and shorter and len(shorter[0]) >= 4 and k_best < len(tokens):
                last, nxt = tokens[k_best - 1], tokens[k_best]
                # Chữ cuối của cụm có thể là của câu hỏi chứ không thuộc tên: "môn kinh tế học gì" ("học gì", không phải
                # "Kinh tế học"), "môn đồ án có mấy tín chỉ" ("có" bỏ dấu trùng "cơ" của "Đồ án cơ sở") -> dùng cụm ngắn hơn.
                # "học" chỉ là động từ khi đứng trước _PARTIAL_VERB_HOC: "môn kinh tế học có mấy tín chỉ" giữ "kinh tế học"
                if (last == "hoc" and nxt in self._PARTIAL_VERB_HOC) or (
                        last != "hoc" and last in self._PARTIAL_END and nxt in self._PARTIAL_END):
                    best = shorter
            if best and len(best[0]) >= 4:
                phrase, codes = best
                k = len(phrase.split())
                if k < len(tokens) and tokens[k] not in self._PARTIAL_END:
                    continue
                ordered = tuple(sorted(codes, key=lambda c: (c not in self.scope, c)))
                return lead.end(), LinkedMention(phrase, None, ordered, "partial", 0.5)
        return None

    @staticmethod
    def _one_word_typo(window: list[str], key: list[str]) -> bool:
        """Lỗi gõ thực tế: đúng một từ sai (hoán vị, thiếu, thừa hay sai một vài chữ), các từ còn lại khớp đúng vị trí.
        Chặn khớp nhầm cụm từ thường ("tiến độ tốt nghiệp và" không được thành "Đồ án tốt nghiệp")."""
        diff = [(a, b) for a, b in zip(window, key) if a != b]
        if len(diff) != 1:
            return False
        a, b = diff[0]
        if a in EntityLinker._PARTIAL_END:
            return False        # chữ khác là từ của câu hỏi ("xử lý cần học trước…" không phải "Xử lý ảnh")
        return min(len(a), len(b)) >= 2 and SequenceMatcher(None, a, b).ratio() >= 0.6

    def _fuzzy(self, norm: str, restrict: frozenset | None = None) -> tuple[int, LinkedMention] | None:
        """Tên học phần gõ sai chính tả: so từng cửa sổ cùng số từ với tên trong ontology. Chỉ chạy khi không tìm
        thấy học phần nào bằng cách khớp chính xác, hoặc (`restrict`) để tách một tên khớp nhiều môn."""
        tokens = norm.split()
        offsets, pos = [], 0
        for tok in tokens:
            pos = norm.index(tok, pos)
            offsets.append(pos)
            pos += len(tok)
        scored: list[tuple[float, str, str, int]] = []
        for width, keys in self._fuzzy_keys.items():
            for i in range(len(tokens) - width + 1):
                window_tokens = tokens[i:i + width]
                window = " ".join(window_tokens)
                for key in keys:
                    if restrict is not None and not self.by_name[key] & restrict:
                        continue
                    if not self._one_word_typo(window_tokens, key.split()):
                        continue
                    matcher = SequenceMatcher(None, window, key, autojunk=False)
                    if matcher.real_quick_ratio() < self.FUZZY_ASK or matcher.quick_ratio() < self.FUZZY_ASK:
                        continue
                    score = matcher.ratio()
                    if score >= self.FUZZY_ASK:
                        scored.append((score, key, window, offsets[i]))
        if not scored:
            return None
        scored.sort(key=lambda item: -item[0])
        best, key, window, start = scored[0]
        codes = set(self.by_name[key])
        for score, other, _, other_start in scored[1:]:
            if other_start == start and best - score < self.FUZZY_MARGIN:
                codes |= self.by_name[other]
        if restrict is not None:
            codes &= restrict
        code, candidates = self._resolve(codes)
        if best < self.FUZZY_ACCEPT or len(candidates) > 1:
            code = None                                     # độ tin cậy thấp: hỏi lại
        return start, LinkedMention(window, code, candidates, "fuzzy", round(best, 3))


_PROGRAM_GROUPS = r"(dai cuong|tong quat|chuyen nghiep|co so nganh|chuyen nganh|bat buoc|tu chon|the chat|quoc phong|ngoai ngu|chinh tri)"
_PROGRAM_PATTERN = (
    r"\b(chuong trinh|ctdt|khung|nganh)\b.*\b(hoc (nhung )?(mon|hoc phan|gi)|gom|co (nhung|bao nhieu|may|cac)|bao nhieu|"
    r"may nam|bao lau|tong (so )?tin chi)\b"
    r"|\b(co |tong )?(bao nhieu|may|tong so) (mon|hoc phan)\b"
    r"|\b(nhung|cac|danh sach|liet ke) (mon|hoc phan) " + _PROGRAM_GROUPS + r"\b"
    r"|\b(nhung|cac|danh sach|liet ke) (mon|hoc phan)\b.*\b(trong|cua|thuoc) (chuong trinh|ctdt|khung|nganh)\b"
    r"|\b(mon|hoc phan) " + _PROGRAM_GROUPS + r"\b.*\b(nao|gi|gom|bao nhieu|may)\b"
    r"|\b(khoi|nhom) (kien thuc|nganh|tot nghiep|i|ii|iii|" + _PROGRAM_GROUPS[1:-1] + r")\b"
    r"|\b(hoc ky|hoc ki|ky|ki) \d{1,2}\b.*\b(co|gom) (nhung |cac |bao nhieu |may )?(mon|hoc phan)\b"
    r"|\b(nhung|cac|bao nhieu|may) (nganh|chuong trinh)( dao tao)?\b"
    r"|\bco (mon|hoc phan) (?!nao\b|gi\b).+ (khong|ko)$"
)
# Hỏi về tình trạng học của chính mình ("các học phần bắt buộc tôi chưa hoàn thành") không phải hỏi cấu trúc CTĐT.
_PERSONAL_STATUS = re.compile(r"\b(toi|em|minh) (chua|da|con|bi|dang no|dang thieu)\b|\b(toi|em|minh)\b.*\b(chua hoan thanh|"
                              r"chua hoc|chua dat|chua qua|con thieu|con no|da hoc|da dat|da qua|da hoan thanh|bi rot|con lai)\b")
_PROGRAM_WORDS = re.compile(r"\b(chuong trinh|ctdt|khung|nganh|khoi|dai cuong|co so nganh|chuyen nganh|tu chon|bat buoc)\b"
                            r"|\bco (mon|hoc phan) (?!nao\b|gi\b).+ (khong|ko)$")      # "có môn X không": CTĐT có X?

# Góc hỏi của GRAD_GAP. "Tiến độ tốt nghiệp" (muốn xem còn thiếu gì) KHÔNG phải hỏi trễ tiến độ.
_PROGRESS_PATTERN = (r"\b(tre tien do|cham tien do|bi tre|bi cham|(kip|dung) tien do (khong|chua)|tien do hoc tap|"
                     r"tien do (cua (toi|em|minh) )?(the nao|ra sao|sao roi|on khong))\b")
_PRIORITY_PATTERN = r"\b(hoc gap|can gap|uu tien hoc|nen uu tien|can uu tien|uu tien mon|uu tien nhung mon)\b"

# ---- điểm số trong hồ sơ. "điểm" có nhiều nghĩa khác: điểm rèn luyện, điểm danh, đặc điểm, sửa điểm, "mấy điểm thì qua"…
_GRADE_WORD = re.compile(r"\b(?:diem|gpa|dtb)\b")
_NOT_GRADE = re.compile(
    r"\b(?:dac|uu|nhuoc|quan|thoi|dia|trong|cao|khuyet|luan|yeu|thang) diem\b|\bdiem (?:ren luyen|danh|chuan|den|f\b|yeu|manh|san|dau vao|xet tuyen|thi dua|de\b|moi (?:qua|dat|duoc))|"
    r"\b(?:sua|doi|thay|nang|cong|phuc khao|cham|xin|them|chinh)\s+(?:\w+\s+)?diem\b|\bdiem (?:\w+ )?thi (?:qua|dat|duoc|rot|truot|khong|moi|tot nghiep|ra truong|hoc bong|loai|xep loai)\b|"
    r"\b(?:can|phai)\b.*\bdiem\b.*\b(?:de|moi|thi)\b|\b(?:hoc bong|cong thuc|cach tinh)\b")
_GPA = re.compile(r"\b(?:gpa|dtb|trung binh|tich luy)\b")
_ALL_GRADES = re.compile(r"\bbang diem\b|\bdiem (?:so )?(?:cua (?:toi|em|minh) )?(?:tat ca |toan bo |ca )?(?:cac|nhung|tat ca|toan bo) (?:mon|hoc phan)\b|\b(?:tat ca|toan bo|cac|nhung) diem\b|"
                         r"\bdiem (?:cac|nhung|tat ca|toan bo)\b|\b(?:mon|hoc phan) nao\b")
_GRADE_OF_ME = re.compile(r"\b(?:xem|cho|biet|tra|coi)\b")
_GRADE_COUNT = re.compile(r"\b(?:bao nhieu|may)\b")
_COMPONENT = re.compile(r"\b(?:giua ky|giua ki|cuoi ky|cuoi ki|qua trinh|thanh phan|chuyen can|thuc hanh|diem thi)\b")


def is_grade_question(norm: str) -> bool:
    return bool(_GRADE_WORD.search(norm)) and not _NOT_GRADE.search(norm)


def grade_params(norm: str, mentions) -> dict:
    """`kind`: course (điểm một/nhiều học phần) | gpa (điểm trung bình tích lũy) | all (cả bảng điểm)."""
    for m in mentions:                       # "điểm Thị giác máy tính" bỏ dấu trông như "điểm thi"
        norm = norm.replace(normalize(m.text), " ", 1)
    if mentions:
        kind = "course"
    elif _GPA.search(norm):
        kind = "gpa"
    elif _ALL_GRADES.search(norm) or (_GRADE_OF_ME.search(norm) and not _GRADE_COUNT.search(norm) and not _leftover(norm)):
        kind = "all"
    else:
        kind = "course"
    return {"kind": kind, **({"component": True} if _COMPONENT.search(norm) else {})}


def missing_course(item) -> bool:
    """Ý định cần học phần mà câu chưa nêu (hỏi GPA / bảng điểm thì không cần)."""
    return item.intent in NEEDS_COURSE and not item.mentions and item.params.get("kind") not in ("gpa", "all")


# ---- luật ý định (đã chuẩn hoá, không dấu). Thứ tự = độ ưu tiên trong một mệnh đề. ----
_RULES: tuple[tuple[str, re.Pattern], ...] = (
    # "vì sao …", và câu hỏi "vì sao không" viết tắt: "sao (em) không có môn X", "môn X sao chưa được đề xuất"
    # (không tính "làm sao …": đó là hỏi cách làm).
    # "sao em phải học môn X" = vì sao phải học.
    (WHY_PLAN, re.compile(r"\b(vi sao|tai sao|ly do|sao lai|giai thich)\b|(?<!lam )\bsao\b(?=.*\b(khong|chua)\b)|"
                          r"(?<!lam )\bsao (?:(?:toi|em|minh) )?phai hoc\b")),
    (SUBSTITUTE, re.compile(r"\b(thay the|thay bang|thay mon|thay cho|doi sang|doi mon|mon khac|khong thich hoc|"
                            r"khong muon hoc|khong hoc duoc|tranh mon)\b")),
    # "X cần học trước môn nào" là hỏi tiên quyết (COURSE_INFO), không phải học vượt.
    (ACCELERATE, re.compile(r"\b(hoc vuot|hoc truoc(?! (?:mon|hoc phan) nao\b)|hoc som|rut ngan|ra truong som|tot nghiep som|hoc nhanh|"
                            r"dang ky them|them mon)\b")),
    # "có bị trễ tiến độ không", "cần học gấp/ưu tiên môn nào": GRAD_GAP, trình bày theo góc hỏi (params["focus"]).
    (GRAD_GAP, re.compile(_PROGRESS_PATTERN + "|" + _PRIORITY_PATTERN)),
    # "rớt những môn nào", "các môn đã rớt", "nợ môn": liệt kê môn rớt. Nếu mệnh đề nêu một học phần cụ thể thì là IMPACT.
    (FAILED_COURSES, re.compile(r"\b(rot|truot|bi f|khong dat|fail|diem f)\b.*\b(nhung mon|mon nao|cac mon|bao nhieu mon|"
                                r"hoc phan nao|nhung hoc phan|cac hoc phan|danh sach)\b|"
                                r"\b(nhung mon|cac mon|danh sach mon|liet ke mon|liet ke cac mon|cac hoc phan|nhung hoc phan|"
                                r"mon nao|hoc phan nao)\b.*\b(rot|truot|bi f|khong dat|fail)\b|"
                                r"\b(no mon|mon no|dang no|mon da rot|mon bi rot|mon rot|hoc phan rot)\b|"
                                r"\b(?:mon|hoc phan)(?: nao)? (?:ma )?(?:toi |em |minh |sinh vien )?(?:con |dang )?chua dat\b")),
    (IMPACT, re.compile(r"\b(rot|truot|bi f|khong dat|khong qua|hoc lai|fail)\b")),
    # "khối tốt nghiệp" là một khối của CTĐT (PROGRAM_INFO), không phải hỏi còn thiếu gì để tốt nghiệp.
    (GRAD_GAP, re.compile(r"\b((?<!khoi )tot nghiep|con thieu|thieu nhung|chua hoc|chua dat|con lai|con no|du dieu kien)\b")),
    # Hỏi về cấu trúc CTĐT: gồm môn gì, bao nhiêu môn/tín chỉ, khối đại cương/cơ sở ngành…, môn bắt buộc/tự chọn,
    # học kỳ N có môn gì, CTĐT của ngành khác, trường có những CTĐT nào.
    (PROGRAM_INFO, re.compile(_PROGRAM_PATTERN)),
    (PLAN_REQUEST, re.compile(r"\b(ke hoach|ki sau|ky sau|ki toi|ky toi|hoc ki|hoc ky|nen hoc|dang ky hoc|"
                              r"hoc nhung mon nao|goi y)\b")),
    (COURSE_INFO, re.compile(r"\b(thong tin|tin chi|tien quyet|song hanh|mo ta|noi dung|chuan dau ra|clo|"
                             r"hoan thanh mon nao|hoc truoc mon nao|dieu kien|la mon gi|ten hoc phan|hoc phan nao|"
                             r"hoc gi|hoc ve gi|hoc nhung gi|day gi|day nhung gi)\b")),
)
_RULES_BY_INTENT = dict(_RULES)          # trùng ý định thì giữ luật đứng sau (luật chung của ý định đó)
_PRIORITY_HINT = re.compile(_PRIORITY_PATTERN)
_PROGRESS_HINT = re.compile(_PROGRESS_PATTERN)


def grad_gap_focus(norm: str) -> str | None:
    """Góc hỏi của GRAD_GAP: "priority" (cần học gấp/ưu tiên môn nào), "progress" (có trễ tiến độ không), None (còn thiếu gì)."""
    if _PRIORITY_HINT.search(norm):
        return "priority"
    if _PROGRESS_HINT.search(norm):
        return "progress"
    return None
_FIELD_RULES = (
    ("name", re.compile(r"\b(ten|la mon gi|thong tin)\b")),
    ("credits", re.compile(r"\b(tin chi|\d+ tc|so tc)\b")),
    ("prerequisites", re.compile(r"\b(tien quyet|hoan thanh|hoc truoc|dieu kien)\b")),
    ("corequisites", re.compile(r"\b(song hanh)\b")),
    ("description", re.compile(r"\b(mo ta|noi dung|hoc gi|day gi)\b")),
    ("outcomes", re.compile(r"\b(chuan dau ra|clo|muc tieu|dau ra)\b")),
)
# Dấu hiệu câu hỏi "nếu rớt X thì ảnh hưởng gì" (kể cả khi X không tìm thấy trong ontology, ví dụ mã sai)
_IMPACT_HINT = re.compile(r"\b(neu|thi|anh huong|bi chan|ket|lien quan)\b|\b[a-z]{2,4}\d{3,4}\b")
_PRONOUN = re.compile(r"\b(mon do|mon nay|mon tren|mon vua roi|hoc phan do|hoc phan nay|mon ay)\b")
# ---- câu hỏi tiếp lược bỏ tên môn ("cho tôi chuẩn đầu ra"): chỉ dùng học phần của lượt trước khi câu KHÔNG nhắc tới
# thứ gì khác. Còn từ lạ (có thể là tên môn không có trong ontology) thì hỏi lại, không trả lời nhầm bằng môn trước.
_FOLLOW_UP_PHRASES = re.compile(
    r"\b(thong tin|tin chi|so tc|tc|tien quyet|song hanh|mo ta|noi dung|chuan dau ra|dau ra|clos?|muc tieu|hoan thanh|"
    r"dieu kien|hoc phan|mon hoc|mon|anh huong|bi chan|lien quan|thay the|thay bang|thay cho|doi sang|khong dat|bi f|"
    r"diem so|diem tong ket|diem|hien tai|giua ky|cuoi ky|giua ki|cuoi ki|qua trinh|thanh phan|sinh vien|bao nhieu|chi tiet|day du|cu the|the nao|nhu the nao|ra sao)\b")
_FOLLOW_UP_WORDS = frozenset(
    "a ah ak ay ban bi biet boi bang cac cai can chi cho co con cua cung duoc dc di do em fail gi giup hay ho hoc hoi "
    "j k ket khac khong ko la lai liet ke luon may minh muon nao nay neu ngoai nhe nhi nhieu nhung no noi nua o oi phai "
    "qua ra rot roi sao so tat ca ten the them thi thich thay toi tra loi tren truoc truot tu u va vay ve voi vs xem "
    "xin yeu cau z day dang".split())
_GENERAL_COURSES = re.compile(r"^(?:(?:co|liet ke|cho|toi|em|minh|biet|xem|cac|nhung|tat ca)\s+)*(?:mon|hoc phan)\s+nao\b|"
                              r"\b(?:cac|nhung|tat ca|bao nhieu|may)\s+(?:cac\s+)?(?:mon|hoc phan)\b")
_OWN_CREDITS = re.compile(r"\b(?:toi|em|minh|sinh vien)\s+(?:(?:da|dang|con|se|phai|can)\s+)*(?:hoc|co|dat|duoc|dang ky)\b")
_NAMED_AFTER = re.compile(r"\b(?:mon|hoc phan|cua|ve)\s+(\w+)")
_BARE_FOLLOW_UP = frozenset("a ah con hoc hoi la minh mon muon nhe nhi nua oi phan sao the thi va vay voi y".split())


# "X là gì", "giới thiệu môn X": hỏi chung về học phần. Luôn trả đủ mọi mục (INFO_FIELDS), không để LLM tự chọn mục:
# cùng một kiểu hỏi mà môn có, môn không có chuẩn đầu ra.
_OVERVIEW = re.compile(
    r"^(?:(?:cho|toi|em|minh|ban|hoi|xin|biet|vay|the|con|va|mon|hoc|phan|do|nay|ay|tren)\s+)*"
    r"(?:la\s+(?:(?:mon|hoc phan|mon hoc|cai)\s+)?(?:gi|nhu the nao|the nao)|(?:gioi thieu|noi|tong quan)(?:\s+(?:ve|cho|toi|em|minh|mon|hoc phan))*)"
    r"(?:\s+(?:vay|the|a|ha|nhi|nhe|voi|ban|do))*$")


def _asks_overview(norm: str, names) -> bool:
    for name in names:
        norm = norm.replace(normalize(name), " ", 1)
    return bool(_OVERVIEW.match(" ".join(norm.split())))


# "mã học phần triết học", "môn X mã gì", "tôi chỉ hỏi cái mã": chỉ hỏi mã. Không tính "mã ngành", "mã sinh viên", "mã nguồn mở"…
CODE_ONLY = ("name",)
# Bỏ dấu thì "mà" cũng thành "ma" ("rớt X mà…"), nên chỉ nhận khi từ đứng sau hợp với "mã".
_CODE_WORD = re.compile(r"\bma\b(?: so\b)?(?=\s*$|\s+(?:hoc phan|mon|hp|gi|la|cua|va|nao|bao nhieu|thoi|vay|voi|a|nhe|di|do|nay|em|ban)\b)"
                        r"(?! cua (?:nganh|lop|sinh vien)\b)")
_CODE_LEAD = frozenset("ma so hoc phan mon hp cho toi em minh biet xem hoi ve cua thong tin xin".split())


def _asks_code(norm: str, mentions: tuple[LinkedMention, ...]) -> bool:
    """Hỏi mã của một học phần gọi bằng tên. Đã ghi sẵn mã ("thông tin mã INS330") thì là hỏi thông tin môn đó."""
    for m in mentions:
        if m.method == "code":
            return False
        norm = norm.replace(normalize(m.text), " ", 1)
    return bool(_CODE_WORD.search(norm))


def _only_gives_code(norm: str, mentions: tuple[LinkedMention, ...]) -> bool:
    """"mã học phần INS330": chỉ nêu mã, không nói hỏi gì -> thông tin học phần đó."""
    if not mentions or any(m.method != "code" for m in mentions):
        return False
    rest = norm
    for m in mentions:
        rest = rest.replace(normalize(m.text), " ", 1)
    return bool(_CODE_WORD.search(rest)) and set(rest.split()) <= _CODE_LEAD | _BARE_FOLLOW_UP


def _leftover(norm: str) -> list[str]:
    """Các từ không thuộc cách hỏi thông thường: có thể là tên một học phần chưa nhận ra."""
    words = _FOLLOW_UP_PHRASES.sub(" ", norm).split()
    # "tooi" (gõ telex sót) -> "toi"
    return [w for w in words if w not in _FOLLOW_UP_WORDS and re.sub(r"(.)\1+", r"\1", w) not in _FOLLOW_UP_WORDS]


def mentions_unlinked_course(norm: str) -> bool:
    """Câu có nêu một học phần cụ thể ("môn XYZ999") mà không nhận ra được."""
    left = set(_leftover(norm))
    return any(m.group(1) in left for m in _NAMED_AFTER.finditer(norm))


_CODE_LIKE = re.compile(r"\b(?!sv\d)[a-z]{2,}\d{2,}\b")          # SV0001 là mã sinh viên, không phải học phần
_NAME_LEAD = re.compile(r"\b(?:ma (?:hoc phan|mon hoc|mon|hp|so)|mon hoc|mon|hoc phan|ma(?= \w+$)|cua|ve|rot|truot|fail)\s+(?=\w)")
_COURSE_WORD = re.compile(r"\b(?:mon|hoc phan|ma)\b")
_NAME_END = re.compile(r"\b(?:la|co|thi|duoc|nao|gi|khong|ko|bao nhieu|may tin chi|hoc xong|hoc ve|vay|a|nhe|nhi|voi|gom|can|anh huong|may diem|diem|"
                       r"tien quyet|song hanh|mo ta|chuan dau ra|dau ra|tin chi)\b")


def unknown_course_phrase(clause: str, intent: str) -> str | None:
    """Cụm từ (đã chuẩn hoá) mà người hỏi dùng để gọi một học phần nhưng không khớp học phần nào; None nếu câu không nêu
    môn nào hoặc không chắc đó là tên môn (khi ấy chỉ hỏi lại, không khẳng định "không có")."""
    norm = normalize(clause)
    left = _leftover(norm)
    code = _CODE_LIKE.search(norm)
    if code and code.group() in left and (intent in NEEDS_COURSE or _COURSE_WORD.search(norm) or _asks_overview(norm, [code.group()])):
        return code.group()
    if not left or _PERSONAL_STATUS.search(norm) or _PROGRAM_WORDS.search(norm):
        return None                                      # "các học phần bắt buộc tôi chưa hoàn thành": không gọi tên môn nào
    if intent == COURSE_INFO and (_GENERAL_COURSES.search(norm) or _OWN_CREDITS.search(norm)):
        return None

    def phrase_from(start: int) -> str | None:
        tail = norm[start:]
        if not tail or tail.split()[0] not in left:
            return None
        end = _NAME_END.search(tail)
        words = (tail[:end.start()] if end else tail).split()
        while words and words[-1] not in left:
            words.pop()                                  # "ipzz á" -> "ipzz"
        phrase = " ".join(words)
        return phrase if re.search(r"[a-z]{2}", phrase) and not re.match(r"sv\d", phrase) else None

    for lead in _NAME_LEAD.finditer(norm):
        phrase = phrase_from(lead.end())
        if phrase and (intent in NEEDS_COURSE or _COURSE_WORD.match(lead.group()) and set(left) <= {*phrase.split(), "ma"}):
            return phrase
    phrase = phrase_from(norm.index(left[0])) if norm.split()[0] == left[0] else None      # "Phép thuật có mấy tín chỉ?", "blockchain là gì"
    if phrase and set(left) <= set(phrase.split()) and (
            intent in NEEDS_COURSE or " cua " not in phrase and _asks_overview(norm, [phrase])):
        return phrase
    return None


def original_text(question: str, phrase: str) -> str:
    """Đoạn có dấu trong câu gốc ứng với cụm từ đã chuẩn hoá (để nhắc lại đúng chữ người hỏi gõ)."""
    words, target = list(re.finditer(r"\w+", question)), phrase.split()
    keys = [normalize(w.group()) for w in words]
    for i in range(len(words) - len(target) + 1):
        if keys[i:i + len(target)] == target:
            return question[words[i].start():words[i + len(target) - 1].end()]
    return phrase


def _from_history(intent: str, norm: str, context: QAContext, *, trusted: bool = False) -> tuple[LinkedMention, ...]:
    """Học phần của lượt trước cho câu hỏi tiếp không nêu môn; () nếu không chắc câu này nói tiếp về môn đó.

    `trusted`: LLM đã khẳng định câu không nhắc học phần nào, nên chỉ chặn khi có từ lạ ngay sau "môn/học phần/của/về"."""
    if intent not in NEEDS_COURSE or not context.last_codes:
        return ()
    if intent == COURSE_INFO and (_GENERAL_COURSES.search(norm) or _OWN_CREDITS.search(norm)):
        return ()                                # "Môn nào có 3 tín chỉ?", "Em học được bao nhiêu tín chỉ?": không hỏi về một môn
    if mentions_unlinked_course(norm) if trusted else _leftover(norm):
        return ()
    return tuple(LinkedMention("(ngữ cảnh)", c, (c,), "context") for c in context.last_codes)


_PUNCT_SPLIT = re.compile(r"(?:[?!;\n]|\.(?!\d))+")          # không cắt "Tiếng Anh B1.2"
_WHY_SPLIT = re.compile(r"\s+(?=(?:vi sao|tai sao|ly do)\b)")
_CREDITS = re.compile(r"(\d{1,2})\s*(?:tin chi|tc)\b")


def _split_clauses(question: str) -> list[str]:
    """Tách theo dấu câu rồi tách tại "vì sao/tại sao/lý do" (trên văn bản đã bỏ dấu, nên mệnh đề trả về là bản chuẩn hoá)."""
    parts = [normalize(p) for p in _PUNCT_SPLIT.split(question) if p.strip()]
    out = [q.strip() for p in parts for q in _WHY_SPLIT.split(p) if q.strip()]
    return out or [normalize(question)]


_SUBSTITUTE_STRONG = re.compile(r"\b(thay the|thay bang|thay mon|thay cho|doi sang|doi mon|mon khac)\b")


def _classify(norm_clause: str) -> str | None:
    if is_grade_question(norm_clause) and not _RULES_BY_INTENT[WHY_PLAN].search(norm_clause):
        return GRADE
    for intent, pattern in _RULES:
        if intent == PROGRAM_INFO and _PERSONAL_STATUS.search(norm_clause):
            continue
        if pattern.search(norm_clause):
            # "không muốn học X" trong yêu cầu lập kế hoạch là ràng buộc (tránh X), không phải xin môn thay thế.
            if intent == SUBSTITUTE and not _SUBSTITUTE_STRONG.search(norm_clause) and _RULES_BY_INTENT[PLAN_REQUEST].search(norm_clause):
                return PLAN_REQUEST
            return intent
    return None


def _params(intent: str, norm: str, mentions: tuple[LinkedMention, ...]) -> dict:
    out: dict = {}
    credits = _CREDITS.search(norm)
    if credits and intent in (ACCELERATE, PLAN_REQUEST):
        out["target_credits"] = float(credits.group(1))
    if intent == GRADE:
        out.update(grade_params(norm, mentions))
    if intent == GRAD_GAP and grad_gap_focus(norm):
        out["focus"] = grad_gap_focus(norm)
    if intent == PLAN_REQUEST:
        if re.search(r"\b(hoc vuot|nhanh|som)\b", norm):
            out["goal"] = "accelerated"
        elif re.search(r"\b(dung han|dung tien do)\b", norm):
            out["goal"] = "on_time"
        avoid = re.search(r"\b(khong thich|khong muon|tranh|bo)\b", norm)
        codes = [m.code for m in mentions if m.code]
        if codes:
            out["avoided_courses" if avoid else "preferred_courses"] = codes
    return out


class RuleBasedParser:
    name = "rules"

    def __init__(self, linker: EntityLinker):
        self.linker = linker

    def parse(self, question: str, context: QAContext | None = None) -> ParsedQuestion:
        context = context or QAContext()
        intents: list[ParsedIntent] = []
        carried: tuple[LinkedMention, ...] = ()
        for clause in _split_clauses(question):
            norm = normalize(clause)
            intent = _classify(norm)
            mentions = self.linker.link(clause, original_text(question, clause))
            if not mentions and _PRONOUN.search(norm) and context.last_codes:
                mentions = tuple(LinkedMention("(ngữ cảnh)", c, (c,), "context") for c in context.last_codes)
            if intent is None and mentions and _asks_overview(norm, (m.text for m in mentions)):
                intent = COURSE_INFO             # "Kỹ thuật lập trình là gì"
            asks_code = intent in (None, COURSE_INFO) and _asks_code(norm, mentions)
            if intent is None and (asks_code and (mentions or not _leftover(_CODE_WORD.sub(" ", norm)))
                                   or _only_gives_code(norm, mentions)):
                intent = COURSE_INFO             # "mã môn triết học", "tôi chỉ hỏi cái mã" (môn của lượt trước)
            if intent is None:
                if mentions:
                    carried = mentions               # mệnh đề chỉ nêu học phần: dùng cho mệnh đề sau
                continue
            named = [m for m in mentions if m.method != "partial"]        # tên gọi thiếu không đổi ý định câu hỏi
            without_names = norm
            for m in named:
                without_names = without_names.replace(normalize(m.text), " ")
            if intent == PROGRAM_INFO and named and not _PROGRAM_WORDS.search(without_names):
                intent = COURSE_INFO             # "Toán rời rạc có bao nhiêu tín chỉ": hỏi một học phần, không phải CTĐT
            if intent == FAILED_COURSES and (named and not _PRONOUN.search(norm) or _IMPACT_HINT.search(norm)):
                intent = IMPACT                  # "rớt CSDL thì kẹt những môn nào", "nếu rớt QQQ1234 thì…": hỏi về một học phần
            if intent in NEEDS_COURSE and not mentions:
                # "Tiên quyết của X là gì? Có mấy tín chỉ?": vế sau nói tiếp về X; không có thì xét lượt hỏi trước
                if intent == GRADE and grade_params(norm, ())["kind"] != "course":
                    pass                             # "GPA của tôi", "xem bảng điểm": không gắn với môn của lượt trước
                else:
                    mentions = carried or _from_history(intent, _CODE_WORD.sub("cai", norm) if asks_code else norm, context)
            if mentions:
                carried = mentions
            fields: tuple[str, ...] = ()
            if intent == COURSE_INFO:
                fields = tuple(f for f, p in _FIELD_RULES if p.search(norm))
                if asks_code:
                    fields = CODE_ONLY + tuple(f for f in fields if f not in CODE_ONLY)
                elif not fields or fields == ("name",):
                    fields = INFO_FIELDS
            intents.append(ParsedIntent(intent, mentions, fields, _params(intent, norm, mentions), clause.strip()))
            if intent == FAILED_COURSES and _RULES_BY_INTENT[GRAD_GAP].search(norm):
                intents.append(ParsedIntent(GRAD_GAP, (), (), {}, clause.strip()))   # "rớt môn nào và còn thiếu gì để tốt nghiệp"
        if not intents:
            mentions = self.linker.link(question)
            if mentions and context.last_intent in NEEDS_COURSE and self._only_names_course(question, mentions):
                # "Còn Mạng máy tính thì sao?", hoặc trả lời "Bạn hỏi môn nào?" bằng tên môn: hỏi lại ý của lượt trước
                intents = [ParsedIntent(context.last_intent, mentions, context.last_fields, {}, question.strip())]
            else:
                intents = [ParsedIntent(UNKNOWN, mentions, clause=question.strip())]
        # "Kỳ sau học môn nào? Vì sao?": WHY_PLAN đứng sau PLAN_REQUEST thì giữ nguyên thứ tự hỏi.
        return ParsedQuestion(question, tuple(intents), self.name)

    @staticmethod
    def _only_names_course(question: str, mentions: tuple[LinkedMention, ...]) -> bool:
        rest = normalize(question)
        for mention in mentions:
            rest = rest.replace(normalize(mention.text), " ", 1)
        return set(rest.split()) <= _BARE_FOLLOW_UP


LLMCall = Callable[[str], str]
LLM_PROMPT = (
    "Bạn chỉ phân tích câu hỏi của sinh viên, KHÔNG trả lời nội dung học vụ và KHÔNG tự đoán mã học phần.\n"
    "Trả về DUY NHẤT một JSON: {\"intents\":[{\"intent\":<một trong " + ",".join(INTENTS) + ">,"
    "\"course_mentions\":[<cụm từ nguyên văn trong câu hỏi>],\"fields\":[<trong " + ",".join(INFO_FIELDS) + ">],"
    "\"params\":{\"target_credits\":<số hoặc bỏ>}}]}.\nCâu hỏi: "
)


class LLMParser:
    """Dùng LLM (được tiêm vào dưới dạng hàm `llm_call(prompt) -> str`) để phân tích câu hỏi khó.

    Chỉ gửi đúng văn bản câu hỏi (không gửi điểm, hồ sơ). Đầu ra bị kiểm chặt: ý định phải thuộc danh sách, cụm
    từ phải xuất hiện trong câu hỏi, mã học phần chỉ có được qua EntityLinker. Sai định dạng -> ném ValueError."""
    name = "llm"

    def __init__(self, linker: EntityLinker, llm_call: LLMCall):
        self.linker, self.llm_call = linker, llm_call

    def parse(self, question: str, context: QAContext | None = None) -> ParsedQuestion:
        raw = self.llm_call(LLM_PROMPT + json.dumps(question, ensure_ascii=False))
        try:
            data = json.loads(raw)
            items = data["intents"]
        except (ValueError, KeyError, TypeError) as exc:
            raise ValueError("LLM_PARSE_INVALID_JSON") from exc
        norm_question = normalize(question)
        context = context or QAContext()
        intents = []
        for item in items if isinstance(items, list) else []:
            intent = item.get("intent") if isinstance(item, dict) else None
            if intent not in INTENTS:
                raise ValueError("LLM_PARSE_INVALID_INTENT")
            if intent == GRADE and not is_grade_question(norm_question):
                raise ValueError("LLM_PARSE_NOT_A_GRADE_QUESTION")      # điểm rèn luyện, xin sửa điểm…: không phải tra điểm
            mentions: list[LinkedMention] = []
            for phrase in item.get("course_mentions") or []:
                if not isinstance(phrase, str) or normalize(phrase) not in norm_question:
                    raise ValueError("LLM_PARSE_MENTION_NOT_IN_QUESTION")   # chống bịa thực thể
                # LLM trả cụm tên gọi thiếu ("an toàn") không kèm chữ "môn": thử lại như "môn an toàn" (chỉ trong CTĐT)
                mentions.extend(self.linker.link(phrase) or self.linker.link("môn " + phrase))
            if not item.get("course_mentions"):          # LLM không thấy tên môn nào: xét học phần của lượt hỏi trước
                if intent != GRADE or grade_params(norm_question, ())["kind"] == "course":
                    mentions.extend(_from_history(intent, norm_question, context, trusted=True))
            fields = tuple(f for f in item.get("fields") or [] if f in INFO_FIELDS)
            if intent == COURSE_INFO and (not fields or _asks_overview(norm_question, item.get("course_mentions") or [])):
                fields = INFO_FIELDS
            if intent == COURSE_INFO and _asks_code(norm_question, tuple(mentions)):       # chỉ hỏi mã: không nhờ LLM chọn mục
                fields = CODE_ONLY + tuple(f for f, p in _FIELD_RULES if f not in CODE_ONLY and p.search(norm_question))
            params = grade_params(norm_question, mentions) if intent == GRADE else {}
            tc = (item.get("params") or {}).get("target_credits")
            if isinstance(tc, (int, float)) and 0 < tc <= 40:
                params["target_credits"] = float(tc)
            if intent == GRAD_GAP and grad_gap_focus(norm_question):
                params["focus"] = grad_gap_focus(norm_question)      # góc hỏi lấy từ câu gốc, không nhờ LLM
            intents.append(ParsedIntent(intent, tuple(mentions), fields, params, question.strip()))
        if not intents:
            raise ValueError("LLM_PARSE_EMPTY")
        return ParsedQuestion(question, tuple(intents), self.name)


class HybridParser:
    """Luật trước (nhanh, xác định, không tốn token); chỉ gọi LLM khi luật không hiểu hoặc thiếu học phần."""

    def __init__(self, linker: EntityLinker, llm_call: LLMCall | None = None):
        self.rules = RuleBasedParser(linker)
        self.llm = LLMParser(linker, llm_call) if llm_call else None

    def parse(self, question: str, context: QAContext | None = None) -> ParsedQuestion:
        parsed = self.rules.parse(question, context)
        weak = any(i.intent == UNKNOWN or missing_course(i) for i in parsed.intents)
        if not weak or self.llm is None:
            return parsed
        try:
            return self.llm.parse(question, context)
        except Exception:      # LLM lỗi/không hợp lệ: quay về kết quả của luật, không làm hỏng câu trả lời
            return ParsedQuestion(question, parsed.intents, "rules(fallback)")
