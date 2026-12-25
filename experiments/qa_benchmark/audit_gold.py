"""Quét những chỗ đáp án vàng KHÁC hoặc KHÔNG THỂ KIỂM CHỨNG bằng ontology (giai đoạn A: chất lượng đáp án vàng).

Không sửa gold, không sửa ontology. Chỉ liệt kê để người có thẩm quyền (cố vấn, phòng đào tạo) đối chiếu CTĐT chính thức:

1. Học phần ontology ghi 0 tín chỉ (hoặc gold dùng tín chỉ khác ontology): quy tắc nào đang áp dụng, nguồn nào đã được xác nhận,
   câu hỏi nào phụ thuộc.
2. Câu COURSE_INFO mà gold khác ontology và KHÔNG có quy tắc đã chốt giải thích (sai lệch chưa giải thích).
3. Dữ liệu thiếu và ranh giới "chưa có" / "không tồn tại": mô tả, chuẩn đầu ra còn trống; câu hỏi có đáp án vàng khẳng định
   "không có tiên quyết/song hành" trong khi ontology không phân biệt được "không có" với "chưa nhập".
4. Câu mà đáp án (danh sách môn, tổng tín chỉ) có chứa học phần tín chỉ đặc biệt, nên tổng phụ thuộc quy tắc.

Nguồn chính thức: `OFFICIAL_SOURCES` bên dưới là nơi DUY NHẤT ghi nhận đã đối chiếu CTĐT nào. Để trống nghĩa là CHƯA đối chiếu.
Báo cáo ghi ra `audit_gold.md`; mã thoát 1 nếu còn sai lệch chưa giải thích hoặc quy tắc chưa có nguồn.

  python -m experiments.qa_benchmark.audit_gold          (chạy từ thư mục gốc, hoặc PYTHONPATH=.)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from rdflib import RDF

from backend.app.config import Config

from .build_questions import SPECIAL_CREDIT
from .reference import BASE, Reference

OUT = Path(__file__).resolve().parent

# Đã đối chiếu CTĐT / quy định chính thức nào cho từng quy tắc? mã học phần -> {"document": ..., "section": ..., "checked_by": ..., "date": ...}
# Điền khi đã có văn bản. KHÔNG điền nếu chưa đối chiếu: báo cáo sẽ đánh dấu "chưa có nguồn".
_DECISION = {"document": "Quyết định của chủ đề tài (Tấn), 2026-12-25: tín chỉ CTĐT = programCredit, không tính tích lũy/GPA (excludedFromAccumulation=true); "
                         "chưa kèm văn bản CTĐT để cố vấn đối chiếu"}
# Học phần đúng là 0 tín chỉ (không có tín chỉ CTĐT riêng): gold lấy đúng giá trị ontology, không cần quy tắc đặc biệt.
ZERO_CREDIT_CONFIRMED: dict[str, str] = {"SH1": "Quyết định của chủ đề tài (Tấn), 2026-12-25: Sinh hoạt Cuối tuần là 0 tín chỉ, giữ nguyên trong ontology"}
OFFICIAL_SOURCES: dict[str, dict] = {c: dict(_DECISION) for c in ("QPAD011", "QPAD02", "QPAD033", "QPAD044", "SOT301")}


def load(name: str) -> list[dict]:
    return [json.loads(l) for l in (OUT / name).read_text(encoding="utf-8").splitlines() if l.strip()]


def gold_codes(gold: dict) -> set[str]:
    out: set[str] = set()
    for key in ("all", "missing_required", "pool", "pool_upper_bound", "due_now_or_earlier", "courses", "owed", "debts", "overdue"):
        if isinstance(gold.get(key), list):
            out |= {c for c in gold[key] if isinstance(c, str)}
    return out


def audit() -> dict:
    ref = Reference(Config.ONTOLOGY_PATH)
    questions = [q for q in load("questions.jsonl")]
    graph = ref.graph
    pe_codes = {str(graph.value(n, BASE.courseCode)).strip().upper() for n in graph.subjects(RDF.type, BASE.PhysicalEducationCourse)
                if graph.value(n, BASE.courseCode) is not None}
    live = {c: r for c, r in ref.courses.items() if not r["archived"]}
    program_credit = {c: (float(graph.value(n, BASE.programCredit)) if graph.value(n, BASE.programCredit) is not None else None)
                      for c, n in ref.node_of.items()}
    excluded = {c: str(graph.value(n, BASE.excludedFromAccumulation)).lower() == "true" for c, n in ref.node_of.items()}

    # 1. tín chỉ: ontology khác giá trị gold dùng
    asks_credit = lambda q, code: code in (q.get("entities") or ()) and "credits" in (q["gold"].get("fields") or {})
    credit_rows = []
    for code, row in sorted(ref.courses.items()):
        onto = row["credits"]
        rule = SPECIAL_CREDIT.get(code)
        pe = code in pe_codes
        if rule is None and onto != 0 and not pe:
            continue
        if rule is None and code in ZERO_CREDIT_CONFIRMED:
            continue                                       # đã xác nhận 0 tín chỉ
        if rule is None and pe:
            continue                                       # GDTC: quy tắc đăng ký riêng, không phải gold khẳng định tín chỉ
        if rule is not None and float(rule[0]) == onto:
            continue                                       # trùng ontology: không có gì để kiểm chứng
        credit_rows.append({
            "code": code, "name": row["name"], "ontology": onto, "gold": float(rule[0]) if rule else None,
            "program_credit": program_credit.get(code), "excluded": excluded.get(code),
            "declared": rule is not None and program_credit.get(code) is not None and float(rule[0]) == program_credit[code],
            "why": rule[1] if rule else "KHÔNG có quy tắc: gold sẽ lấy đúng giá trị ontology",
            "has_rule": rule is not None, "archived": row["archived"],
            "official_source": OFFICIAL_SOURCES.get(code),
            "asked_by": sorted(q["id"] for q in questions if asks_credit(q, code)),
            "in_answers": sorted(q["id"] for q in questions if code in gold_codes(q["gold"]) and not asks_credit(q, code))})

    # 2. COURSE_INFO: gold so với ontology
    unexplained, explained = [], []
    for q in questions:
        fields = q["gold"].get("fields")
        if not fields or q["primary_intent"] != "COURSE_INFO" or not q.get("entities"):
            continue
        code = q["entities"][0]
        info = ref.course_info(code)
        for field, want in fields.items():
            have = info.get(field)
            if field == "credits" and code in SPECIAL_CREDIT:
                if float(want) != float(SPECIAL_CREDIT[code][0]):
                    unexplained.append((q["id"], code, field, want, f"khác cả quy tắc đã chốt ({SPECIAL_CREDIT[code][0]})"))
                elif float(want) != have:
                    explained.append((q["id"], code, field, have, want))
                continue
            if field in ("prerequisites", "corequisites"):
                have, want = sorted(have), sorted(want)
            if have != want and not (field == "description" and not have and not want):
                unexplained.append((q["id"], code, field, want, f"ontology: {have!r}"))

    # 3. dữ liệu thiếu
    no_desc = sorted(c for c, r in live.items() if not r["description"])
    no_clo = sorted(c for c, r in live.items() if not r["outcomes"])
    asked = {q["entities"][0] for q in questions if q["primary_intent"] == "COURSE_INFO" and q.get("entities")}
    expect_missing_bad = []
    for q in questions:
        g = q["gold"]
        if not g.get("fields") or not q.get("entities"):
            continue
        info = ref.course_info(q["entities"][0])
        for f in g.get("expect_missing", ()):
            if info.get(f if f != "outcomes" else "outcomes"):
                expect_missing_bad.append((q["id"], q["entities"][0], f, "gold nói thiếu nhưng ontology có dữ liệu"))
        for f in ("description", "outcomes"):
            if f in g["fields"] and not info.get(f) and f not in g.get("expect_missing", ()):
                expect_missing_bad.append((q["id"], q["entities"][0], f, "ontology trống nhưng gold không đánh dấu expect_missing"))
    asserted_empty = sorted((q["id"], q["entities"][0], f) for q in questions if q["gold"].get("fields") and q.get("entities")
                            for f in ("prerequisites", "corequisites") if f in q["gold"]["fields"] and not q["gold"]["fields"][f])

    # 4. đáp án tổng hợp chứa học phần tín chỉ đặc biệt
    special = {c for c, r in SPECIAL_CREDIT.items() if c in ref.courses and float(r[0]) != ref.courses[c]["credits"]}
    totals = sorted((q["id"], sorted(gold_codes(q["gold"]) & special)) for q in questions
                    if q["gold"].get("type") in ("program_courses", "program_overview") or "missing_required_credits" in q["gold"]
                    if gold_codes(q["gold"]) & special or "missing_required_credits" in q["gold"])
    return {"ref": ref, "n_questions": len(questions), "credit_rows": credit_rows, "unexplained": unexplained, "explained": explained,
            "no_desc": no_desc, "no_clo": no_clo, "asked": asked, "expect_missing_bad": expect_missing_bad,
            "asserted_empty": asserted_empty, "totals": totals, "live": live}


def render(a: dict) -> str:
    ref, rows = a["ref"], a["credit_rows"]
    ids = lambda xs, n=12: ", ".join(xs[:n]) + (f" … (+{len(xs) - n})" if len(xs) > n else "") if xs else "-"
    out = ["# Rà soát đáp án vàng so với ontology", "",
           f"Ontology sha256 `{ref.file_sha256[:16]}…`; {a['n_questions']} câu; {len(a['live'])} học phần chưa lưu trữ. "
           "Sinh bởi `audit_gold.py`; không sửa gold hay ontology.", "",
           "## 1. Học phần mà tín chỉ trong ontology khác tín chỉ gold dùng", "",
           "| Mã | Tên | `credit` | `programCredit` | Không tính tích lũy/GPA | Gold dùng | Quy tắc | Nguồn chính thức | Câu hỏi tín chỉ | Có trong đáp án khác |", "|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        src = r["official_source"]
        pc = "" if r["program_credit"] is None else format(r["program_credit"], "g")
        out.append(f"| {r['code']} | {r['name']} | {r['ontology']:g} | {pc} | {'có' if r['excluded'] else 'không'} | "
                   f"{'' if r['gold'] is None else format(r['gold'], 'g')} | {r['why']}{' (khớp programCredit trong ontology)' if r['declared'] else ''} | "
                   f"{'**CHƯA có nguồn**' if not src else src.get('document', '?')} | {ids(r['asked_by'], 4)} | {ids(r['in_answers'], 4)} |")
    if not rows:
        out.append("| (không có) | | | | | | | | | |")
    out += ["", "Cách ontology biểu diễn: `credit` = tín chỉ tính tích lũy/GPA (0 nghĩa là không tính); `programCredit` = tín chỉ của học phần trong khung "
            "CTĐT; `excludedFromAccumulation` = có bị loại khỏi tín chỉ tích lũy và GPA không. Gold dùng `programCredit` khi có.",
            "Việc cần làm: đối chiếu từng dòng với CTĐT/quy định chính thức, ghi nguồn vào `OFFICIAL_SOURCES`. Nếu số tín chỉ chính thức khác "
            "`programCredit`, sửa `programCredit` trong ontology (và tăng phiên bản), không sửa bảng trong code; phải làm trước khi đóng băng.", "",
            "## 2. Câu COURSE_INFO mà gold khác ontology", "",
            f"- Có quy tắc đã chốt giải thích: **{len(a['explained'])}** câu ({ids([e[0] for e in a['explained']])}).",
            f"- **Chưa giải thích: {len(a['unexplained'])}** câu."]
    out += [f"  - {i} ({c}, {f}): gold={w!r}; {n}" for i, c, f, w, n in a["unexplained"]]
    out += ["", "## 3. Dữ liệu thiếu: \"chưa có\" khác \"không tồn tại\"", "",
            f"- Học phần chưa có mô tả: **{len(a['no_desc'])}**/{len(a['live'])}; chưa có chuẩn đầu ra: **{len(a['no_clo'])}**/{len(a['live'])}. "
            f"Trong số đó được câu hỏi nhắc tới: mô tả {len(set(a['no_desc']) & a['asked'])}, chuẩn đầu ra {len(set(a['no_clo']) & a['asked'])}.",
            f"- `expect_missing` không khớp ontology: **{len(a['expect_missing_bad'])}**."]
    out += [f"  - {i} ({c}, {f}): {n}" for i, c, f, n in a["expect_missing_bad"]]
    out += [f"- Gold khẳng định \"không có tiên quyết/song hành\" (danh sách rỗng): **{len(a['asserted_empty'])}** câu "
            f"({ids([x[0] for x in a['asserted_empty']])}). Ontology không phân biệt được \"không có\" với \"chưa nhập\", nên các đáp án "
            "phủ định này chỉ đúng nếu dữ liệu tiên quyết của học phần đã đủ. Cần cố vấn xác nhận, hoặc giới hạn câu hỏi ở học phần đã rà.", "",
            "## 4. Đáp án tổng hợp phụ thuộc tín chỉ đặc biệt", "",
            f"- **{len(a['totals'])}** câu có danh sách môn/tổng tín chỉ chứa học phần ở mục 1: {ids([t[0] for t in a['totals']])}.", ""]
    todo = [r["code"] for r in rows if r["has_rule"] and not r["official_source"]]
    out += ["## Kết luận", "",
            f"- Quy tắc tín chỉ chưa có nguồn chính thức: **{len(todo)}** ({', '.join(todo) or '-'}).",
            f"- Sai lệch gold–ontology chưa giải thích: **{len(a['unexplained'])}**.",
            f"- `expect_missing` sai: **{len(a['expect_missing_bad'])}**.",
            f"- Học phần 0 tín chỉ không có quy tắc: **{sum(1 for r in rows if not r['has_rule'])}**."]
    return "\n".join(out) + "\n"


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    a = audit()
    text = render(a)
    (OUT / "audit_gold.md").write_text(text, encoding="utf-8")
    todo = [r for r in a["credit_rows"] if not r["has_rule"] or (r["has_rule"] and not r["official_source"])]
    print(text.split("## Kết luận")[-1].strip())
    return 1 if (todo or a["unexplained"] or a["expect_missing_bad"]) else 0


if __name__ == "__main__":
    sys.exit(main())
