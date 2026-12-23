"""Bộ nối Gemini (function calling) cho lớp hiểu câu hỏi. Dùng client giả: không gọi mạng, không cần khóa API."""
import json
from types import SimpleNamespace

import pytest

pytest.importorskip("google.genai")

from backend.app.config import Config
from backend.app.qa import EntityLinker, HybridParser, normalize
from backend.app.qa import understanding as U
from backend.app.qa.llm_gemini import (SYSTEM_INSTRUCTION, UNSUPPORTED_TOOL, GeminiIntentCaller, build_llm_call,
                                       calls_to_intents, tool_declarations)
from backend.app.services.recommendation_engine import RecommendationEngine


@pytest.fixture(scope="module")
def engine():
    return RecommendationEngine(Config.ONTOLOGY_PATH)


@pytest.fixture(scope="module")
def linker(engine):
    return EntityLinker(engine.course_data)


@pytest.fixture(scope="module")
def course(engine):
    code = next(c for c, d in engine.course_data.items() if len(normalize(d["name"])) > 8)
    return code, engine.course_data[code]["name"]


def call(name, **args):
    return SimpleNamespace(name=name, args=args)


class FakeClient:
    """Giả `genai.Client`: ghi lại request, trả các function call đã định sẵn."""

    def __init__(self, calls=None, error=None):
        self.requests, self._calls, self._error = [], calls, error
        self.models = self

    def generate_content(self, model, contents, config):
        self.requests.append({"model": model, "contents": contents, "config": config})
        if self._error:
            raise self._error
        return SimpleNamespace(function_calls=self._calls)


def test_declarations_cover_every_intent_and_never_ask_for_course_codes():
    names = [d["name"] for d in tool_declarations()]
    assert set(names) == set(U.INTENTS) | {UNSUPPORTED_TOOL}
    for decl in tool_declarations():
        props = decl["parameters_json_schema"]["properties"]
        assert not {"code", "course_code", "course_codes"} & set(props)      # chỉ cụm từ nguyên văn, không mã môn
    info = next(d for d in tool_declarations() if d["name"] == U.COURSE_INFO)
    assert info["parameters_json_schema"]["properties"]["fields"]["items"]["enum"] == list(U.INFO_FIELDS)


def test_calls_are_converted_to_llm_parser_contract():
    out = calls_to_intents([call(U.COURSE_INFO, course_mentions=["lập trình web"], fields=["credits"]),
                            call(U.ACCELERATE, target_credits=24), call(UNSUPPORTED_TOOL)])
    assert out == {"intents": [
        {"intent": U.COURSE_INFO, "course_mentions": ["lập trình web"], "fields": ["credits"]},
        {"intent": U.ACCELERATE, "course_mentions": [], "params": {"target_credits": 24}}]}
    assert calls_to_intents(None) == {"intents": []}


def test_caller_sends_only_question_with_forced_function_calling(linker, course):
    code, name = course
    client = FakeClient([call(U.IMPACT, course_mentions=[name])])
    caller = GeminiIntentCaller("test-model", client=client)
    parsed = HybridParser(linker, caller).parse(f"{name} mà toang thì sao")     # luật không hiểu -> gọi Gemini
    assert parsed.parser == "llm" and parsed.primary.intent == U.IMPACT
    assert code in {c for m in parsed.primary.mentions for c in m.candidates}
    req = client.requests[0]
    assert req["contents"] == f"{name} mà toang thì sao"                    # chỉ câu hỏi, không hồ sơ, không prompt JSON
    assert req["model"] == "test-model" and req["config"].temperature == 0
    assert req["config"].system_instruction == SYSTEM_INSTRUCTION
    assert req["config"].tool_config.function_calling_config.mode.value == "ANY"
    assert req["config"].automatic_function_calling.disable is True


def test_rules_first_gemini_not_called_when_rules_understand(linker):
    client = FakeClient([call(U.GRAD_GAP)])
    HybridParser(linker, GeminiIntentCaller("m", client=client)).parse("Em còn thiếu gì để tốt nghiệp?")
    assert client.requests == []


@pytest.mark.parametrize("calls", [
    [call(UNSUPPORTED_TOOL)],                                             # ngoài phạm vi
    [],                                                                   # không gọi hàm nào
    [call(U.IMPACT, course_mentions=["Nhập môn vũ trụ học"])],            # bịa cụm từ không có trong câu hỏi
    [call("DROP_DATABASE")],                                              # hàm lạ
])
def test_bad_or_empty_gemini_output_falls_back_to_rules(linker, calls):
    parsed = HybridParser(linker, GeminiIntentCaller("m", client=FakeClient(calls))).parse("hôm nay trời đẹp quá")
    assert parsed.parser == "rules(fallback)" and [i.intent for i in parsed.intents] == [U.UNKNOWN]


def test_network_error_falls_back_to_rules(linker):
    caller = GeminiIntentCaller("m", client=FakeClient(error=TimeoutError("quota")))
    assert HybridParser(linker, caller).parse("trời đẹp").parser == "rules(fallback)"


def test_caller_output_is_valid_json(course):
    _, name = course
    raw = GeminiIntentCaller("m", client=FakeClient([call(U.SUBSTITUTE, course_mentions=[name])]))(U.LLM_PROMPT + json.dumps(name, ensure_ascii=False))
    assert json.loads(raw)["intents"][0]["intent"] == U.SUBSTITUTE


@pytest.mark.parametrize("cfg", [
    {"QA_LLM_PROVIDER": "none", "GEMINI_API_KEY": "k", "GEMINI_MODEL": "m"},
    {"QA_LLM_PROVIDER": "gemini", "GEMINI_API_KEY": None, "GEMINI_MODEL": "m"},
    {"QA_LLM_PROVIDER": "gemini", "GEMINI_API_KEY": "k", "GEMINI_MODEL": None},
])
def test_build_llm_call_disabled_unless_fully_configured(cfg):
    assert build_llm_call(SimpleNamespace(**cfg)) is None


def test_build_llm_call_gemini(monkeypatch):
    built = {}
    monkeypatch.setattr("google.genai.Client", lambda **kw: built.update(kw) or FakeClient())
    llm = build_llm_call(SimpleNamespace(QA_LLM_PROVIDER="Gemini", GEMINI_API_KEY="k", GEMINI_MODEL="m", QA_LLM_TIMEOUT_S=5))
    assert isinstance(llm, GeminiIntentCaller) and built["api_key"] == "k" and built["http_options"].timeout == 5000
