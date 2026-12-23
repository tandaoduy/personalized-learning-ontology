"""Bộ nối Gemini cho lớp hiểu câu hỏi, dùng function calling.

Gemini chỉ được làm một việc: chọn ý định (tool) và trích *cụm từ nguyên văn* trong câu hỏi. Nó không thấy kết quả
tool, không thấy hồ sơ sinh viên, không trả mã học phần, không sinh SPARQL. Đầu ra được chuyển thành JSON đúng hợp đồng
của `LLMParser` (`{"intents": [...]}`), nên mọi kiểm tra chống bịa của `LLMParser` vẫn áp dụng nguyên vẹn.

Dùng:
    llm_call = build_llm_call(Config)          # None nếu chưa cấu hình -> router chỉ dùng luật
    router = QAToolRouter(engine, service, run_store, llm_call=llm_call)
"""
from __future__ import annotations

import json
import logging
from typing import Any, Iterable

from .understanding import (ACCELERATE, COURSE_INFO, FAILED_COURSES, GRAD_GAP, GRADE, IMPACT, INFO_FIELDS, LLM_PROMPT, PLAN_REQUEST, PROGRAM_INFO, SUBSTITUTE,
                            WHY_PLAN, LLMCall)

log = logging.getLogger(__name__)

UNSUPPORTED_TOOL = "UNSUPPORTED"

SYSTEM_INSTRUCTION = (
    "Bạn là bộ phân loại câu hỏi học vụ của sinh viên. Nhiệm vụ DUY NHẤT: gọi hàm phù hợp với từng ý trong câu hỏi.\n"
    "- Câu hỏi có nhiều ý thì gọi nhiều hàm, đúng thứ tự trong câu.\n"
    "- course_mentions: chép NGUYÊN VĂN cụm từ chỉ học phần (tên hoặc mã) xuất hiện trong câu hỏi. Không tự đoán mã, "
    "không dịch, không sửa chính tả, không thêm học phần không có trong câu hỏi.\n"
    "- Không trả lời nội dung học vụ (tín chỉ, tiên quyết, ...). Không viết văn bản.\n"
    "- Câu hỏi không thuộc học vụ hoặc không khớp hàm nào thì gọi " + UNSUPPORTED_TOOL + "."
)

_MENTIONS = {"type": "array", "items": {"type": "string"},
             "description": "Cụm từ nguyên văn trong câu hỏi chỉ học phần (tên hoặc mã)."}
_TARGET = {"type": "number", "description": "Số tín chỉ sinh viên muốn đăng ký, chỉ khi câu hỏi nêu rõ."}


def _decl(name: str, description: str, properties: dict | None = None, required: Iterable[str] = ()) -> dict:
    schema: dict[str, Any] = {"type": "object", "properties": properties or {}}
    if required:
        schema["required"] = list(required)
    return {"name": name, "description": description, "parameters_json_schema": schema}


def tool_declarations() -> list[dict]:
    """Khai báo hàm cho Gemini. Tên hàm = tên ý định của `understanding.py`."""
    return [
        _decl(COURSE_INFO, "Hỏi thông tin một hoặc nhiều học phần: tên, tín chỉ, tiên quyết, song hành, mô tả, chuẩn đầu ra.",
              {"course_mentions": _MENTIONS,
               "fields": {"type": "array", "items": {"type": "string", "enum": list(INFO_FIELDS)},
                          "description": "Trường được hỏi; bỏ trống nếu hỏi chung."}}, ["course_mentions"]),
        _decl(IMPACT, "Rớt/không đạt/học lại một học phần thì những học phần nào bị ảnh hưởng.",
              {"course_mentions": _MENTIONS}, ["course_mentions"]),
        _decl(SUBSTITUTE, "Muốn thay một học phần (không thích, không muốn học) bằng học phần khác.",
              {"course_mentions": _MENTIONS}, ["course_mentions"]),
        _decl(GRAD_GAP, "Sinh viên còn thiếu gì, còn bao nhiêu tín chỉ để tốt nghiệp."),
        _decl(FAILED_COURSES, "Liệt kê các học phần sinh viên đã rớt / đang nợ (không nêu học phần cụ thể)."),
        _decl(GRADE, "Hỏi điểm số của sinh viên: điểm một hoặc nhiều học phần, điểm trung bình tích lũy (GPA), bảng điểm. "
                     "KHÔNG dùng cho điểm rèn luyện, điểm chuẩn, xin sửa điểm.", {"course_mentions": _MENTIONS}),
        _decl(ACCELERATE, "Có thể học vượt, học trước, ra trường sớm với những học phần nào.",
              {"target_credits": _TARGET}),
        _decl(PLAN_REQUEST, "Xin gợi ý / lập kế hoạch học tập cho học kỳ tới.",
              {"course_mentions": _MENTIONS, "target_credits": _TARGET}),
        _decl(WHY_PLAN, "Hỏi vì sao hệ thống đề xuất kế hoạch này, hoặc vì sao có một học phần trong kế hoạch.",
              {"course_mentions": _MENTIONS}),
        _decl(PROGRAM_INFO, "Hỏi về chương trình đào tạo (CTĐT): gồm những môn gì, có bao nhiêu môn/tín chỉ, khối kiến thức "
                            "(đại cương, cơ sở ngành, ngành, tốt nghiệp, thể chất, ngoại ngữ), môn bắt buộc/tự chọn, học kỳ N có môn gì, "
                            "CTĐT của ngành khác, trường có những CTĐT nào, học mấy năm."),
        _decl(UNSUPPORTED_TOOL, "Câu hỏi ngoài phạm vi học vụ hoặc không khớp hàm nào ở trên."),
    ]


def calls_to_intents(calls: Iterable[Any]) -> dict:
    """Chuyển danh sách function call (có `.name`, `.args`) thành JSON theo hợp đồng của `LLMParser`.

    Chỉ chuyển; mọi kiểm tra (ý định hợp lệ, cụm từ có trong câu hỏi, liên kết mã học phần) do `LLMParser` làm.
    Gọi UNSUPPORTED (hoặc không gọi hàm nào) cho danh sách rỗng -> `LLMParser` báo `LLM_PARSE_EMPTY` và
    `HybridParser` quay về kết quả của luật."""
    intents = []
    for call in calls or ():
        name = getattr(call, "name", None)
        args = dict(getattr(call, "args", None) or {})
        if name == UNSUPPORTED_TOOL:
            continue
        item: dict[str, Any] = {"intent": name, "course_mentions": list(args.get("course_mentions") or [])}
        if args.get("fields"):
            item["fields"] = list(args["fields"])
        if args.get("target_credits") is not None:
            item["params"] = {"target_credits": args["target_credits"]}
        intents.append(item)
    return {"intents": intents}


def _question_from_prompt(prompt: str) -> str:
    """`LLMParser` gửi `LLM_PROMPT + json(câu hỏi)`. Với function calling, hướng dẫn nằm ở system instruction và
    khai báo hàm, nên chỉ gửi câu hỏi cho Gemini."""
    if prompt.startswith(LLM_PROMPT):
        try:
            return json.loads(prompt[len(LLM_PROMPT):])
        except ValueError:
            pass
    return prompt


class GeminiIntentCaller:
    """Hàm `llm_call(prompt) -> str` dùng Gemini function calling.

    `client` có thể tiêm vào (để test); mặc định tạo `google.genai.Client(api_key=...)`.
    Lỗi mạng/quota được ném ra để `HybridParser` quay về kết quả của luật."""

    def __init__(self, model: str, api_key: str | None = None, client: Any = None, timeout_s: float = 15.0):
        from google.genai import types        # nhập muộn: không cài google-genai thì phần còn lại vẫn chạy

        if not model:
            raise ValueError("GEMINI_MODEL_MISSING")
        self.model, self._types = model, types
        if client is None:
            from google import genai
            client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=int(timeout_s * 1000)))
        self.client = client
        self.config = types.GenerateContentConfig(
            system_instruction=SYSTEM_INSTRUCTION,
            temperature=0,
            tools=[types.Tool(function_declarations=[types.FunctionDeclaration(**d) for d in tool_declarations()])],
            tool_config=types.ToolConfig(function_calling_config=types.FunctionCallingConfig(mode="ANY")),
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )

    def __call__(self, prompt: str) -> str:
        question = _question_from_prompt(prompt)
        response = self.client.models.generate_content(model=self.model, contents=question, config=self.config)
        return json.dumps(calls_to_intents(response.function_calls or ()), ensure_ascii=False)


def build_llm_call(config: Any) -> LLMCall | None:
    """Tạo `llm_call` theo cấu hình. Trả None (chỉ dùng luật) nếu `QA_LLM_PROVIDER` không phải "gemini",
    thiếu khóa/tên model, hoặc chưa cài google-genai."""
    provider = (getattr(config, "QA_LLM_PROVIDER", "") or "").strip().lower()
    if provider != "gemini":
        return None
    api_key, model = getattr(config, "GEMINI_API_KEY", None), getattr(config, "GEMINI_MODEL", None)
    if not api_key or not model:
        log.warning("QA_LLM_PROVIDER=gemini nhưng thiếu GEMINI_API_KEY hoặc GEMINI_MODEL; chỉ dùng bộ luật.")
        return None
    try:
        return GeminiIntentCaller(model, api_key=api_key, timeout_s=float(getattr(config, "QA_LLM_TIMEOUT_S", 15)))
    except ImportError:
        log.warning("Chưa cài google-genai (pip install google-genai); chỉ dùng bộ luật.")
        return None
