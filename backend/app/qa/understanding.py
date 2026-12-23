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

COURSE_INFO, IMPACT, GRAD_GAP, SUBSTITUTE = "COURSE_INFO", "IMPACT", "GRAD_GAP", "SUBSTITUTE"
ACCELERATE, WHY_PLAN, PLAN_REQUEST, UNKNOWN = "ACCELERATE", "WHY_PLAN", "PLAN_REQUEST", "UNKNOWN"
FAILED_COURSES = "FAILED_COURSES"
INTENTS = (COURSE_INFO, IMPACT, GRAD_GAP, SUBSTITUTE, ACCELERATE, WHY_PLAN, PLAN_REQUEST, FAILED_COURSES)
NEEDS_COURSE = frozenset({COURSE_INFO, IMPACT, SUBSTITUTE})
# Ý định trả lời theo hồ sơ của một sinh viên (cố vấn phải nêu sinh viên nào); COURSE_INFO không cần.
NEEDS_STUDENT = frozenset({IMPACT, GRAD_GAP, SUBSTITUTE, ACCELERATE, WHY_PLAN, PLAN_REQUEST, FAILED_COURSES})
INFO_FIELDS = ("name", "credits", "prerequisites", "corequisites", "description", "outcomes")


def normalize(text: str) -> str:
    """Hạ chữ thường, bỏ dấu tiếng Việt (đ -> d), gộp khoảng trắng; dùng để so khớp không phân biệt dấu."""
    text = unicodedata.normalize("NFD", text.lower().replace("đ", "d"))
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", text)).strip()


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
    """Ngữ cảnh hội thoại để hiểu "môn đó", "kế hoạch vừa rồi"."""
    last_codes: tuple[str, ...] = ()
    last_run_id: str | None = None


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
        self._fuzzy_keys: dict[int, list[str]] = {}
        for key, method in self.method.items():
            if method == "name" and len(key) >= self.FUZZY_MIN_LEN and len(key.split()) >= 2:
                self._fuzzy_keys.setdefault(len(key.split()), []).append(key)

    def _resolve(self, codes) -> tuple[str | None, tuple[str, ...]]:
        codes = sorted(codes)
        if len(codes) > 1 and self.scope:
            codes = [c for c in codes if c in self.scope] or codes
        return (codes[0] if len(codes) == 1 else None), tuple(codes)

    def link(self, text: str) -> tuple[LinkedMention, ...]:
        norm = normalize(text)
        taken: list[tuple[int, int]] = []
        found: list[tuple[int, LinkedMention]] = []

        def free(a, b):
            return all(b <= s or a >= e for s, e in taken)

        for m in self.CODE_RE.finditer(norm):                # mã chữ+số (INS326) hoặc chỉ gồm số (85097)
            code = m.group().upper()
            if code in self.codes and free(m.start(), m.end()):
                taken.append((m.start(), m.end()))
                found.append((m.start(), LinkedMention(m.group().upper(), code, (code,), "code")))
        for name in self._names_by_length:          # dài trước: "Lập trình hướng đối tượng" thắng "Lập trình"
            for m in re.finditer(r"(?<!\w)" + re.escape(name) + r"(?!\w)", norm):
                if not free(m.start(), m.end()):
                    continue
                taken.append((m.start(), m.end()))
                code, codes = self._resolve(self.by_name[name])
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
        return tuple(mention for _, mention in sorted(found, key=lambda item: item[0]))

    @staticmethod
    def _one_word_typo(window: list[str], key: list[str]) -> bool:
        """Lỗi gõ thực tế: đúng một từ sai (hoán vị, thiếu, thừa hay sai một vài chữ), các từ còn lại khớp đúng vị trí.
        Chặn khớp nhầm cụm từ thường ("tiến độ tốt nghiệp và" không được thành "Đồ án tốt nghiệp")."""
        diff = [(a, b) for a, b in zip(window, key) if a != b]
        if len(diff) != 1:
            return False
        a, b = diff[0]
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


# ---- luật ý định (đã chuẩn hoá, không dấu). Thứ tự = độ ưu tiên trong một mệnh đề. ----
_RULES: tuple[tuple[str, re.Pattern], ...] = (
    # "vì sao …", và câu hỏi "vì sao không" viết tắt: "sao (em) không có môn X", "môn X sao chưa được đề xuất"
    # (không tính "làm sao …": đó là hỏi cách làm).
    (WHY_PLAN, re.compile(r"\b(vi sao|tai sao|ly do|sao lai|giai thich)\b|(?<!lam )\bsao\b(?=.*\b(khong|chua)\b)")),
    (SUBSTITUTE, re.compile(r"\b(thay the|thay bang|thay mon|thay cho|doi sang|doi mon|mon khac|khong thich hoc|"
                            r"khong muon hoc|khong hoc duoc|tranh mon)\b")),
    (ACCELERATE, re.compile(r"\b(hoc vuot|hoc truoc|hoc som|rut ngan|ra truong som|tot nghiep som|hoc nhanh|"
                            r"dang ky them|them mon)\b")),
    # "rớt những môn nào", "các môn đã rớt", "nợ môn": liệt kê môn rớt. Nếu mệnh đề nêu một học phần cụ thể thì là IMPACT.
    (FAILED_COURSES, re.compile(r"\b(rot|truot|bi f|khong dat|fail|diem f)\b.*\b(nhung mon|mon nao|cac mon|bao nhieu mon|"
                                r"hoc phan nao|nhung hoc phan|cac hoc phan|danh sach)\b|"
                                r"\b(nhung mon|cac mon|danh sach mon|liet ke mon|liet ke cac mon|cac hoc phan|nhung hoc phan|"
                                r"mon nao|hoc phan nao)\b.*\b(rot|truot|bi f|khong dat|fail)\b|"
                                r"\b(no mon|mon no|dang no|mon da rot|mon bi rot|mon rot|hoc phan rot)\b")),
    (IMPACT, re.compile(r"\b(rot|truot|bi f|khong dat|khong qua|hoc lai|fail)\b")),
    (GRAD_GAP, re.compile(r"\b(tot nghiep|con thieu|thieu nhung|chua hoc|chua dat|con lai|con no|du dieu kien)\b")),
    (PLAN_REQUEST, re.compile(r"\b(ke hoach|ki sau|ky sau|ki toi|ky toi|hoc ki|hoc ky|nen hoc|dang ky hoc|"
                              r"hoc nhung mon nao|goi y)\b")),
    (COURSE_INFO, re.compile(r"\b(thong tin|tin chi|tien quyet|song hanh|mo ta|noi dung|chuan dau ra|clo|"
                             r"hoan thanh mon nao|hoc truoc mon nao|dieu kien|la mon gi|ten hoc phan|hoc phan nao)\b")),
)
_RULES_BY_INTENT = dict(_RULES)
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
_PUNCT_SPLIT = re.compile(r"[?.!;\n]+")
_WHY_SPLIT = re.compile(r"\s+(?=(?:vi sao|tai sao|ly do)\b)")
_CREDITS = re.compile(r"(\d{1,2})\s*(?:tin chi|tc)\b")


def _split_clauses(question: str) -> list[str]:
    """Tách theo dấu câu rồi tách tại "vì sao/tại sao/lý do" (trên văn bản đã bỏ dấu, nên mệnh đề trả về là bản chuẩn hoá)."""
    parts = [normalize(p) for p in _PUNCT_SPLIT.split(question) if p.strip()]
    out = [q.strip() for p in parts for q in _WHY_SPLIT.split(p) if q.strip()]
    return out or [normalize(question)]


_SUBSTITUTE_STRONG = re.compile(r"\b(thay the|thay bang|thay mon|thay cho|doi sang|doi mon|mon khac)\b")


def _classify(norm_clause: str) -> str | None:
    for intent, pattern in _RULES:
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
            mentions = self.linker.link(clause)
            if not mentions and _PRONOUN.search(norm) and context.last_codes:
                mentions = tuple(LinkedMention("(ngữ cảnh)", c, (c,), "context") for c in context.last_codes)
            if intent is None:
                if mentions:
                    carried = mentions               # mệnh đề chỉ nêu học phần: dùng cho mệnh đề sau
                continue
            if intent == FAILED_COURSES and (mentions and not _PRONOUN.search(norm) or _IMPACT_HINT.search(norm)):
                intent = IMPACT                  # "rớt CSDL thì kẹt những môn nào", "nếu rớt QQQ1234 thì…": hỏi về một học phần
            if intent in NEEDS_COURSE and not mentions:
                mentions = carried               # "Tiên quyết của X là gì? Có mấy tín chỉ?": vế sau nói tiếp về X
            if mentions:
                carried = mentions
            fields: tuple[str, ...] = ()
            if intent == COURSE_INFO:
                fields = tuple(f for f, p in _FIELD_RULES if p.search(norm))
                if not fields or fields == ("name",):
                    fields = INFO_FIELDS
            intents.append(ParsedIntent(intent, mentions, fields, _params(intent, norm, mentions), clause.strip()))
            if intent == FAILED_COURSES and _RULES_BY_INTENT[GRAD_GAP].search(norm):
                intents.append(ParsedIntent(GRAD_GAP, (), (), {}, clause.strip()))   # "rớt môn nào và còn thiếu gì để tốt nghiệp"
        if not intents:
            intents = [ParsedIntent(UNKNOWN, self.linker.link(question), clause=question.strip())]
        # "Kỳ sau học môn nào? Vì sao?": WHY_PLAN đứng sau PLAN_REQUEST thì giữ nguyên thứ tự hỏi.
        return ParsedQuestion(question, tuple(intents), self.name)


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
        intents = []
        for item in items if isinstance(items, list) else []:
            intent = item.get("intent") if isinstance(item, dict) else None
            if intent not in INTENTS:
                raise ValueError("LLM_PARSE_INVALID_INTENT")
            mentions: list[LinkedMention] = []
            for phrase in item.get("course_mentions") or []:
                if not isinstance(phrase, str) or normalize(phrase) not in norm_question:
                    raise ValueError("LLM_PARSE_MENTION_NOT_IN_QUESTION")   # chống bịa thực thể
                mentions.extend(self.linker.link(phrase))
            fields = tuple(f for f in item.get("fields") or [] if f in INFO_FIELDS)
            if intent == COURSE_INFO and not fields:
                fields = INFO_FIELDS
            params = {}
            tc = (item.get("params") or {}).get("target_credits")
            if isinstance(tc, (int, float)) and 0 < tc <= 40:
                params["target_credits"] = float(tc)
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
        weak = any(i.intent == UNKNOWN or (i.intent in NEEDS_COURSE and not i.mentions) for i in parsed.intents)
        if not weak or self.llm is None:
            return parsed
        try:
            return self.llm.parse(question, context)
        except Exception:      # LLM lỗi/không hợp lệ: quay về kết quả của luật, không làm hỏng câu trả lời
            return ParsedQuestion(question, parsed.intents, "rules(fallback)")
