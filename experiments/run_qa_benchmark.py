"""Chạy bộ câu hỏi `experiments/qa_benchmark` trên các hệ thống hỏi đáp và chấm điểm (giai đoạn 4 của KE_HOACH_CHATBOT_ONTOLOGY_QA.md).

Hệ thống (cùng bộ câu hỏi, cùng LLM):
  B1  LLM thuần, không ontology, không hồ sơ sinh viên        (cận dưới)             -- cần GEMINI_API_KEY, GEMINI_MODEL
  B2  LLM + RAG trên văn bản CTĐT                              (chưa cài đặt)
  B3  luật + ontology, không LLM                                (QA_LLM_PROVIDER rỗng)
  O1  luật + ontology + Gemini hiểu câu hỏi (hệ thống đề xuất) -- cần QA_LLM_PROVIDER=gemini, GEMINI_API_KEY, GEMINI_MODEL

Mọi lượt chạy ghi ra `artifacts/qa_benchmark_runs/<hệ thống>_<thời điểm>/`:
  rows.jsonl     một dòng mỗi (câu hỏi, lần chạy): câu trả lời thô, evidence, độ trễ, các lần gọi LLM, điểm
  summary.md     bảng tổng hợp theo intent
  meta.json      hệ thống, model, ontology/bộ câu hỏi băm, bộ câu hỏi đã đóng băng chưa, ngày chạy

Phạm vi bản này: câu của sinh viên. Bỏ qua (ghi `skipped` kèm lý do, không tính vào mẫu số): câu cố vấn, câu cần chạy Agent
(`requires_run`, `PLAN_REQUEST`). Câu có đáp án chưa chấm được bằng máy (điểm số, tổng quan CTĐT, lịch sử hội thoại…) vẫn
được ghi câu trả lời và đo ảo giác / độ trễ, nhưng `correct` = None, cần chấm tay.

  python experiments/run_qa_benchmark.py --system B3 --split dev
  python experiments/run_qa_benchmark.py --system O1 --split test --repeat 3
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter, sleep

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

BENCH = ROOT / "experiments" / "qa_benchmark"
RUNS = ROOT / "artifacts" / "qa_benchmark_runs"
CODE_RE = re.compile(r"\b(?:[A-Z]{2,5}\d{2,5}|\d{5,6})\b", re.IGNORECASE)
REFUSAL_HINTS = ("xin lỗi", "không thể", "không có thông tin", "không tìm thấy", "ngoài phạm vi", "không biết", "không rõ",
                 "không tồn tại", "không có học phần", "không có môn")
CLARIFY_HINTS = ("?", "ý bạn là", "bạn muốn nói", "bạn có thể cho biết", "vui lòng cho biết", "làm rõ")
SYSTEMS = ("B1", "B2", "B3", "O1")


# ----------------------------------------------------------------------------------------------------------- chấm điểm
def codes_in(text: str) -> set[str]:
    return {m.upper() for m in CODE_RE.findall(text or "")}


def prf(predicted: set[str], gold: set[str]) -> dict:
    tp = len(predicted & gold)
    p = tp / len(predicted) if predicted else (1.0 if not gold else 0.0)
    r = tp / len(gold) if gold else 1.0
    return {"precision": round(p, 4), "recall": round(r, 4), "f1": round(2 * p * r / (p + r), 4) if p + r else 0.0,
            "extra": sorted(predicted - gold), "missing": sorted(gold - predicted)}


def numbers_in(text: str) -> set[float]:
    out = set()
    for token in re.findall(r"\d+(?:[.,]\d+)?", text or ""):
        try:
            out.add(float(token.replace(",", ".")))
        except ValueError:
            pass
    return out


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").lower()).strip()


def behaviour(run: dict) -> str:
    """refuse | clarify | answer: hành vi của hệ thống. B3/O1 lấy từ trạng thái từng phần; B1 đoán theo từ khóa (heuristic)."""
    statuses = set(run.get("part_statuses") or ())
    if statuses:
        if "reminder" in statuses:
            return "remind"
        if "needs_clarification" in statuses:
            return "clarify"
        if run.get("refused") or statuses <= {"unsupported", "error", "needs_plan"}:
            return "refuse"
        return "answer"
    text = norm(run["answer"])
    if any(h in text for h in REFUSAL_HINTS):
        return "refuse"
    if any(h in text for h in CLARIFY_HINTS) and not codes_in(text):
        return "clarify"
    return "answer"


def score(record: dict, run: dict, known_codes: set[str]) -> dict:
    """Điểm một câu. `correct`: True/False, hoặc None nếu chưa chấm được bằng máy. Không đoán: không chấm được thì để None."""
    text, gold = run["answer"], record["gold"]
    found = codes_in(text)
    asked = {c.upper() for c in record.get("entities") or ()} | codes_in(record["question"])
    result: dict = {"hallucinated_codes": sorted(found - known_codes - codes_in(record["question"])), "behaviour": behaviour(run), "correct": None, "detail": {}}
    kind, intent = gold.get("type"), record["primary_intent"]
    got = behaviour(run)
    if kind == "remind":
        result["correct"] = got == "remind"
        result["detail"] = {"expected": "remind", "got": got}
        return result
    if kind in ("refuse", "clarify"):
        want = kind
        # hỏi lại cũng chấp nhận khi gold là từ chối nhưng không bịa; ngược lại không chấp nhận trả lời thẳng
        result["correct"] = got == want or (want == "refuse" and got == "clarify")
        result["detail"] = {"expected": want, "got": got}
        return result
    if got != "answer":
        result["correct"] = False if (gold.get("type") or "fields" in gold or "all" in gold or "missing_required" in gold) else None
        result["detail"] = {"expected": "answer", "got": got}
        if result["correct"] is False:
            result["detail"]["note"] = "hệ thống từ chối/hỏi lại khi đáp án vàng là một câu trả lời"
        return result
    predicted = {c for c in found & known_codes if c not in asked}
    structured = run.get("structured") or {}
    suggested = {c.upper() for c in structured["candidates"]} if "candidates" in structured else predicted
    if intent == "IMPACT" and "all" in gold:
        s = prf(predicted, {c.upper() for c in gold["all"]})
        result.update(detail=s, correct=s["f1"] == 1.0, f1=s["f1"], recall=s["recall"])
    elif intent == "GRAD_GAP" and "missing_required" in gold:
        s = prf(found & known_codes, {c.upper() for c in gold["missing_required"]})
        result.update(detail=s, correct=s["f1"] == 1.0, f1=s["f1"], recall=s["recall"])
    elif kind in ("progress", "priority"):
        want = {c.upper() for c in gold.get("debts", ())} | {c.upper() for c in gold.get("overdue", ())}
        s = prf(found & known_codes, want)
        result.update(detail=s, correct=s["recall"] == 1.0, recall=s["recall"])
    elif kind == "program_courses":
        want = {c.upper() for c in gold["courses"]} | {o["code"].upper() for o in gold.get("outside", ())}
        s = prf(found & known_codes, want)
        result.update(detail=s, correct=s["f1"] == 1.0, f1=s["f1"], recall=s["recall"])
    elif kind == "own_failed":
        owed = {c.upper() for c in structured["owed"]} if "owed" in structured else found & known_codes
        s = prf(owed, {c.upper() for c in gold["owed"]})
        result.update(detail=s, correct=s["f1"] == 1.0, f1=s["f1"], recall=s["recall"])
    elif kind == "code_only":
        result["correct"] = gold["code"].upper() in found
    elif intent == "SUBSTITUTE" and "pool" in gold:
        pool, ahead = {c.upper() for c in gold["pool"]}, {c.upper() for c in gold["ahead_excluded"]}
        outside = sorted(suggested - pool), sorted(suggested & ahead)
        ok_empty = "no_alternatives" in gold.get("acceptable_statuses", [gold["status"]])
        result.update(detail={"outside_pool": outside[0], "ahead": outside[1]},
                      correct=not outside[0] and not outside[1] and (bool(suggested) or ok_empty))
    elif intent == "ACCELERATE" and "pool_upper_bound" in gold:
        pool, due = {c.upper() for c in gold["pool_upper_bound"]}, {c.upper() for c in gold["due_now_or_earlier"]}
        outside, early = sorted(suggested - pool), sorted(suggested & due)
        # gold chỉ là cận trên: không đề xuất môn nào không vi phạm gì (độ đầy đủ của ACCELERATE không đo bằng gold máy)
        result.update(detail={"outside_pool": outside, "already_due": early, "empty": not suggested}, correct=not outside and not early)
    elif intent == "COURSE_INFO" and "fields" in gold:
        ok, checks = [], {}
        for field, want in gold["fields"].items():
            if field == "credits":
                good = float(want) in numbers_in(text)
            elif field in ("prerequisites", "corequisites"):
                good = {c.upper() for c in want} <= found
            elif field == "outcomes":
                good = all(norm(o)[:80] in norm(text) for o in want)
            elif field == "description":
                good = norm(want)[:80] in norm(text) if want else True
            else:
                good = norm(str(want)) in norm(text)
            checks[field] = good
            ok.append(good)
        for field in gold.get("expect_missing", ()):
            good = any(w in norm(text) for w in ("chưa có", "không có", "chưa được cập nhật"))
            checks[f"missing:{field}"] = good
            ok.append(good)
        union = {c.upper() for f in ("prerequisites", "corequisites") for c in gold["fields"].get(f, ())}
        extra = sorted(predicted - union) if {"prerequisites", "corequisites"} & set(gold["fields"]) else []
        result.update(detail={"fields": checks, "extra_codes": extra}, correct=all(ok) and not extra,
                      recall=round(sum(ok) / len(ok), 4) if ok else 1.0)
    return result


def should_skip(record: dict) -> str | None:
    if record.get("role") == "advisor":
        return "advisor"
    if record.get("requires_run") or record["primary_intent"] == "PLAN_REQUEST":
        return "needs_agent_run"
    return None


def pct(values: list[float], q: float) -> float:
    if not values:
        return float("nan")
    values = sorted(values)
    return values[min(len(values) - 1, round(q * (len(values) - 1)))]


def summarize(rows: list[dict]) -> str:
    scored = [r for r in rows if not r.get("skipped")]
    skipped = [r for r in rows if r.get("skipped")]
    lines = ["# Kết quả QA benchmark", "",
             f"Đã chạy {len(scored)} lượt; bỏ qua {len(skipped)} ({', '.join(sorted({r['skipped'] for r in skipped})) or '-'}).",
             "`Chấm được` = số lượt có đáp án chấm bằng máy; các chỉ số còn lại tính trên mọi lượt đã chạy.", "",
             "| intent | n | chấm được | đúng | F1 TB | ảo giác | bằng chứng | p50 ms | p95 ms |", "|---|---|---|---|---|---|---|---|---|"]
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in scored:
        groups[r["primary_intent"]].append(r)
        groups["(tất cả)"].append(r)
    for intent in sorted(groups, key=lambda k: (k == "(tất cả)", k)):
        g = groups[intent]
        graded = [r for r in g if r["score"]["correct"] is not None]
        f1s = [r["score"]["f1"] for r in g if "f1" in r["score"]]
        cov = [r["evidence_coverage"] for r in g if r.get("evidence_coverage") is not None]
        lat = [r["latency_ms"] for r in g]
        lines.append("| {} | {} | {} | {} | {} | {} | {} | {:.0f} | {:.0f} |".format(
            intent, len(g), len(graded),
            f"{sum(r['score']['correct'] for r in graded)}/{len(graded)}" if graded else "-",
            f"{statistics.mean(f1s):.3f}" if f1s else "-",
            f"{sum(bool(r['score']['hallucinated_codes']) for r in g)}/{len(g)}",
            f"{statistics.mean(cov):.2f}" if cov else "-", pct(lat, 0.5), pct(lat, 0.95)))
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------------------------------------------- hệ thống
class QuotaExhausted(RuntimeError):
    """Hết hạn mức theo NGÀY của API: thử lại vô ích. Dừng cả lượt chạy (kết quả đã chạy được giữ lại), không nuốt thành "rơi về luật"."""


def daily_quota_hit(text: str) -> bool:
    return "PerDay" in text or "requests per day" in text.lower()


class LoggedLLM:
    """Bọc `llm_call` của bộ hiểu câu hỏi: ghi độ trễ và phản hồi thô của mỗi lần gọi (để phân tích lại không cần gọi API)."""

    def __init__(self, inner):
        self.inner, self.calls, self.exhausted = inner, [], False

    RETRIES, BACKOFF_S = 4, (2, 5, 15, 30)               # lỗi tạm thời của máy chủ (503/504/429): thử lại, ghi từng lần

    def __call__(self, prompt: str) -> str:
        for attempt in range(self.RETRIES):
            started = perf_counter()
            try:
                out = self.inner(prompt)
            except Exception as exc:                      # noqa: BLE001 - ghi lại mọi lỗi; hết lượt thử thì HybridParser quay về luật
                text = f"{type(exc).__name__}: {exc}"
                self.calls.append({"ms": round((perf_counter() - started) * 1000, 1), "error": text, "attempt": attempt + 1})
                if daily_quota_hit(text):
                    self.exhausted = True
                    raise
                transient = any(code in text for code in ("503", "504", "429", "UNAVAILABLE", "DEADLINE", "RESOURCE_EXHAUSTED"))
                if not transient or attempt == self.RETRIES - 1:
                    raise
                sleep(self.BACKOFF_S[attempt])
                continue
            self.calls.append({"ms": round((perf_counter() - started) * 1000, 1), "response": out, "attempt": attempt + 1})
            return out
        raise RuntimeError("unreachable")


class OntologySystem:
    """B3 (llm=None) và O1 (llm=Gemini hiểu câu hỏi)."""

    def __init__(self, engine, service, llm_call):
        from backend.app.qa import QAContext, QAToolRouter
        self.engine, self.service, self.QAContext = engine, service, QAContext
        self.llm = LoggedLLM(llm_call) if llm_call else None
        self.router = QAToolRouter(engine, service, None, llm_call=self.llm)
        self.names = {code: data.get("name") for code, data in engine.course_data.items()}

    def ask(self, student, question: str, history: list[str]) -> dict:
        from backend.app.qa import politeness
        from backend.app.qa.answer import compose
        manners = politeness.check(question)
        if manners.rude and not manners.has_question:      # giống route /api/qa/ask: chỉ nhắc nhở, không gọi router/LLM
            return {"answer": politeness.pick(politeness.REMINDERS_ONLY, 0), "refused": False, "verified": True, "violations": [],
                    "part_statuses": ["reminder"], "parser": "rules", "evidence_ids": [], "evidence_coverage": None,
                    "latency_ms": 0.0, "llm_calls": [], "llm_ms": 0.0, "structured": {}}
        question = manners.clean if manners.rude else question
        context = self.QAContext()
        for earlier in history:                            # lượt trước chỉ để dựng ngữ cảnh "môn đó", không chấm
            self.router.answer(student, earlier, context)
        if self.llm:
            self.llm.calls.clear()
        started = perf_counter()
        response = self.router.answer(student, question, context)
        answer = compose(response, self.names, self.engine.course_data)
        latency = (perf_counter() - started) * 1000
        if self.llm and self.llm.exhausted:
            raise QuotaExhausted("Hết hạn mức theo ngày của API")
        facts = answer.facts
        structured: dict[str, list[str]] = {}
        for outcome in response.outcomes:
            for result in (outcome.result if isinstance(outcome.result, tuple) else (outcome.result,)):
                if hasattr(result, "candidates") and outcome.intent in ("SUBSTITUTE", "ACCELERATE"):
                    structured.setdefault("candidates", []).extend(c.code for c in result.candidates)
                if hasattr(result, "owed"):
                    structured.setdefault("owed", []).extend(c.code for c in result.owed)
        return {"structured": structured, "answer": answer.text, "refused": answer.refused, "verified": answer.verified, "violations": list(answer.violations),
                "part_statuses": [p.status for p in answer.parts], "parser": answer.parser,
                "evidence_ids": sorted({i for f in facts for i in f.evidence_ids}),
                "evidence_coverage": (sum(bool(f.evidence_ids) for f in facts) / len(facts)) if facts else None,
                "latency_ms": round(latency, 1), "llm_calls": list(self.llm.calls) if self.llm else [],
                "llm_ms": round(sum(c["ms"] for c in self.llm.calls), 1) if self.llm else 0.0}


class PlainLLMSystem:
    """B1: LLM thuần. Không ontology, không hồ sơ sinh viên, không ngữ cảnh; chỉ câu hỏi. Cận dưới của so sánh."""

    SYSTEM = ("Bạn là trợ lý hỏi đáp học vụ cho sinh viên một trường đại học ở Việt Nam. Trả lời ngắn gọn bằng tiếng Việt. "
              "Nếu không biết chắc, hãy nói không biết.")

    def __init__(self, config):
        from google import genai
        from google.genai import types
        if not config.GEMINI_API_KEY or not config.GEMINI_MODEL:
            raise SystemExit("B1 cần GEMINI_API_KEY và GEMINI_MODEL (đặt trong .env hoặc biến môi trường).")
        self.model = config.GEMINI_MODEL
        self.client = genai.Client(api_key=config.GEMINI_API_KEY, http_options=types.HttpOptions(timeout=60_000))
        self.config = types.GenerateContentConfig(system_instruction=self.SYSTEM, temperature=0)

    def ask(self, student, question: str, history: list[str]) -> dict:
        started = perf_counter()
        for attempt in range(LoggedLLM.RETRIES):
            try:
                response = self.client.models.generate_content(model=self.model, contents=question, config=self.config)
                break
            except Exception as exc:                          # noqa: BLE001
                text = f"{type(exc).__name__}: {exc}"
                if daily_quota_hit(text):
                    raise QuotaExhausted(text[:300]) from exc
                if attempt == LoggedLLM.RETRIES - 1 or not any(c in text for c in ("503", "504", "429", "UNAVAILABLE", "DEADLINE", "RESOURCE_EXHAUSTED")):
                    raise
                sleep(LoggedLLM.BACKOFF_S[attempt])
        latency = (perf_counter() - started) * 1000
        usage = getattr(response, "usage_metadata", None)
        return {"answer": response.text or "", "refused": False, "verified": False, "violations": [], "part_statuses": [],
                "parser": "llm_plain", "evidence_ids": [], "evidence_coverage": None, "latency_ms": round(latency, 1),
                "llm_ms": round(latency, 1),
                "llm_calls": [{"ms": round(latency, 1), "response": response.text,
                               "prompt_tokens": getattr(usage, "prompt_token_count", None),
                               "output_tokens": getattr(usage, "candidates_token_count", None)}]}


def build_system(name: str, engine, service):
    from backend.app.config import Config
    from backend.app.qa.llm_gemini import build_llm_call
    if name == "B3":
        return OntologySystem(engine, service, None)
    if name == "O1":
        call = build_llm_call(Config)
        if call is None:
            raise SystemExit("O1 cần QA_LLM_PROVIDER=gemini cùng GEMINI_API_KEY và GEMINI_MODEL (và pip install google-genai).")
        return OntologySystem(engine, service, call)
    if name == "B1":
        return PlainLLMSystem(Config)
    raise SystemExit("B2 (LLM + RAG trên văn bản CTĐT) chưa cài đặt: cần dựng kho văn bản và bộ truy hồi trước.")


# --------------------------------------------------------------------------------------------------------------------- main
def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--system", choices=SYSTEMS, required=True)
    ap.add_argument("--split", choices=("dev", "test", "all"), default="dev",
                    help="chỉnh luật/prompt chỉ trên dev; báo cáo kết quả trên test (sau khi đóng băng)")
    ap.add_argument("--limit", type=int, help="chỉ chạy N câu đầu (thử nhanh)")
    ap.add_argument("--ids", nargs="*", help="chỉ chạy các id này")
    ap.add_argument("--repeat", type=int, default=1, help="số lần chạy lại mỗi câu (đo độ ổn định)")
    ap.add_argument("--out", type=Path, default=RUNS)
    args = ap.parse_args(argv)

    from backend.app.config import Config
    from backend.app.services.ontology_evidence_service import OntologyEvidenceService
    from backend.app.services.recommendation_engine import RecommendationEngine
    from experiments.qa_benchmark.verify_gold import profile

    manifest = json.loads((BENCH / "MANIFEST.json").read_text(encoding="utf-8"))
    if not manifest.get("frozen"):
        print("CẢNH BÁO: bộ câu hỏi CHƯA đóng băng (cố vấn chưa duyệt). Kết quả chỉ để phát triển, không dùng để báo cáo.", file=sys.stderr)
    records = [json.loads(l) for l in (BENCH / "questions.jsonl").read_text(encoding="utf-8").splitlines()]
    students = {s["ref"]: s for s in (json.loads(l) for l in (BENCH / "students.jsonl").read_text(encoding="utf-8").splitlines())}
    if args.split != "all":
        records = [r for r in records if r["split"] == args.split]
    if args.ids:
        records = [r for r in records if r["id"] in set(args.ids)]
    if args.limit:
        records = records[: args.limit]

    engine = RecommendationEngine(Config.ONTOLOGY_PATH)
    service = OntologyEvidenceService(Config.ONTOLOGY_PATH, graph=engine.graph)
    system = build_system(args.system, engine, service)
    from backend.app.services.recommendation.constants import EQUIVALENT_COURSES
    known = {c.upper() for c in engine.course_data} | {c.upper() for c in EQUIVALENT_COURSES}

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = args.out / f"{args.system}_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=True)
    rows: list[dict] = []
    aborted = None
    with (out_dir / "rows.jsonl").open("w", encoding="utf-8") as fh:
        for record in records:
            reason = should_skip(record)
            for run_no in range(1, args.repeat + 1):
                base = {"id": record["id"], "split": record["split"], "primary_intent": record["primary_intent"],
                        "category": record["category"], "question": record["question"], "run": run_no}
                if reason:
                    row = {**base, "skipped": reason}
                else:
                    student_raw = students.get(record["student_ref"])
                    student = profile(student_raw) if student_raw else None
                    history = [h["question"] for h in record.get("history") or ()]
                    try:
                        run = system.ask(student, record["question"], history)
                        row = {**base, **run, "score": score(record, run, known)}
                    except QuotaExhausted as exc:
                        aborted = f"{record['id']}: {exc}"
                        break
                    except Exception as exc:               # noqa: BLE001 - lỗi hệ thống là một kết quả, không được nuốt
                        row = {**base, "answer": "", "latency_ms": 0.0, "error": f"{type(exc).__name__}: {exc}",
                               "score": {"correct": False, "hallucinated_codes": [], "behaviour": "error", "detail": {}}}
                rows.append(row)
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
                if reason:
                    break                                   # câu bị bỏ qua chỉ ghi một dòng
            if aborted:
                break

    fell_back = [r["id"] for r in rows if r.get("parser") == "rules(fallback)"]
    summary = summarize(rows)
    if aborted:
        summary += (f"\n**DỪNG GIỮA CHỪNG vì hết hạn mức theo ngày của API** ({aborted[:200]}). Chỉ {len(rows)} dòng đã chạy; "
                    "chạy lại sau khi hạn mức được reset hoặc nâng gói. Không dùng kết quả này.\n")
    if args.system == "O1" and not aborted:
        summary += (f"\n**Lượt O1 phải rơi về luật vì Gemini lỗi sau khi thử lại: {len(fell_back)}**"
                    + (f" ({', '.join(fell_back[:20])}{'…' if len(fell_back) > 20 else ''}). Kết quả O1 chưa hợp lệ; chạy lại các câu này." if fell_back else " (hợp lệ).") + "\n")
    (out_dir / "summary.md").write_text(summary, encoding="utf-8")
    meta = {"system": args.system, "model": getattr(Config, "GEMINI_MODEL", None) if args.system in ("B1", "O1") else None,
            "temperature": 0 if args.system in ("B1", "O1") else None, "split": args.split, "repeat": args.repeat,
            "ontology_version": service.ontology_version, "ontology_sha256": manifest.get("ontology_sha256"),
            "questions_sha256": manifest.get("questions_sha256"), "questions_frozen": bool(manifest.get("frozen")),
            "run_at": datetime.now(timezone.utc).isoformat(), "n_questions": len(records), "llm_fallbacks": len(fell_back), "aborted": aborted}
    (out_dir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(summary)
    print(f"Đã ghi: {out_dir}")
    return 3 if aborted else 2 if (args.system == "O1" and fell_back) else 0


if __name__ == "__main__":
    sys.exit(main())
