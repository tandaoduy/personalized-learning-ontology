"""Lớp hiểu câu hỏi: câu hỏi tiếng Việt -> (ý định, thực thể, tham số). KHÔNG trả lời nội dung học vụ.

Nguyên tắc: bộ phân tích chỉ *hiểu* câu hỏi. Mã học phần chỉ được chấp nhận khi `EntityLinker` tìm thấy nó trong
ontology (engine.course_data); LLM (nếu dùng) chỉ trả về cụm từ thô nằm trong câu hỏi, không bao giờ tự trả mã học phần.
"""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Callable

COURSE_INFO, IMPACT, GRAD_GAP, SUBSTITUTE = "COURSE_INFO", "IMPACT", "GRAD_GAP", "SUBSTITUTE"
ACCELERATE, WHY_PLAN, PLAN_REQUEST, UNKNOWN = "ACCELERATE", "WHY_PLAN", "PLAN_REQUEST", "UNKNOWN"
INTENTS = (COURSE_INFO, IMPACT, GRAD_GAP, SUBSTITUTE, ACCELERATE, WHY_PLAN, PLAN_REQUEST)
NEEDS_COURSE = frozenset({COURSE_INFO, IMPACT, SUBSTITUTE})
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
    method: str = "name"                   # code | name | context

    @property
    def ambiguous(self) -> bool:
        return self.code is None and len(self.candidates) > 1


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


class EntityLinker:
    """Gán cụm từ trong câu hỏi cho học phần trong ontology (mã học phần hoặc tên, không phân biệt dấu)."""

    CODE_RE = re.compile(r"\b[a-z]{2,4}\d{3,4}\b")

    def __init__(self, course_data: dict, scope: frozenset | None = None):
        self.codes = {c.upper() for c in course_data}
        self.scope = scope or frozenset()
        self.by_name: dict[str, set[str]] = {}
        for code, data in course_data.items():
            for name in (data.get("name"), data.get("name_en")):
                key = normalize(name or "")
                if len(key) >= 4:
                    self.by_name.setdefault(key, set()).add(code.upper())
        self._names_by_length = sorted(self.by_name, key=len, reverse=True)

    def link(self, text: str) -> tuple[LinkedMention, ...]:
        norm = normalize(text)
        taken: list[tuple[int, int]] = []
        found: list[tuple[int, LinkedMention]] = []

        def free(a, b):
            return all(b <= s or a >= e for s, e in taken)

        for m in self.CODE_RE.finditer(norm):
            code = m.group().upper()
            if code in self.codes and free(m.start(), m.end()):
                taken.append((m.start(), m.end()))
                found.append((m.start(), LinkedMention(m.group().upper(), code, (code,), "code")))
        for name in self._names_by_length:          # tên dài trước: "Lập trình hướng đối tượng" thắng "Lập trình"
            for m in re.finditer(r"(?<!\w)" + re.escape(name) + r"(?!\w)", norm):
                if not free(m.start(), m.end()):
                    continue
                taken.append((m.start(), m.end()))
                codes = sorted(self.by_name[name])
                if len(codes) > 1 and self.scope:
                    in_scope = [c for c in codes if c in self.scope]
                    codes = in_scope or codes
                found.append((m.start(), LinkedMention(name, codes[0] if len(codes) == 1 else None, tuple(codes), "name")))
        return tuple(mention for _, mention in sorted(found, key=lambda item: item[0]))


# ---- luật ý định (đã chuẩn hoá, không dấu). Thứ tự = độ ưu tiên trong một mệnh đề. ----
_RULES: tuple[tuple[str, re.Pattern], ...] = (
    (WHY_PLAN, re.compile(r"\b(vi sao|tai sao|ly do|sao lai|giai thich)\b")),
    (SUBSTITUTE, re.compile(r"\b(thay the|thay bang|thay mon|thay cho|doi sang|doi mon|mon khac|khong thich hoc|"
                            r"khong muon hoc|khong hoc duoc|tranh mon)\b")),
    (ACCELERATE, re.compile(r"\b(hoc vuot|hoc truoc|hoc som|rut ngan|ra truong som|tot nghiep som|hoc nhanh|"
                            r"dang ky them|them mon)\b")),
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
            if intent in NEEDS_COURSE and not mentions:
                mentions = carried
            fields: tuple[str, ...] = ()
            if intent == COURSE_INFO:
                fields = tuple(f for f, p in _FIELD_RULES if p.search(norm))
                if not fields or fields == ("name",):
                    fields = INFO_FIELDS
            intents.append(ParsedIntent(intent, mentions, fields, _params(intent, norm, mentions), clause.strip()))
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
