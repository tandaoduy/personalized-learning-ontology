"""Xuất file Excel duyệt bộ câu hỏi cho hai người đánh giá độc lập.

  python -m experiments.qa_benchmark.export_review_xlsx            # -> review/phieu_duyet_bo_cau_hoi.xlsx
  python -m experiments.qa_benchmark.export_review_xlsx --force    # ghi đè (MẤT nhận xét đã điền trong file cũ)

Cùng nguồn với phiếu PDF (questions.jsonl). Bằng chứng là các triple đọc thẳng từ ontology bằng `reference.py`; triple nào
không có trong đồ thị thì script dừng, không in. File chỉ có công thức, Excel tự tính khi mở.
"""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.worksheet.datavalidation import DataValidation

from backend.app.config import Config

from .build_questions import OUT, Builder, describe_gold
from .export_review_pdf import CATEGORY_VI, INTENT_VI, who
from .reference import BASE

TARGET = OUT / "review" / "phieu_duyet_bo_cau_hoi.xlsx"
SITUATIONS = OUT / "50_cau_hoi_tinh_huong.xlsx"
REPRESENTATIVE = 90
MAX_TRIPLES = 30
STATUSES = ("Đúng", "Sai", "Cần chỉnh sửa")
QUERIES = {
    "course_exists": "Mã học phần có trong danh mục không", "course_credit": "Số tín chỉ trong danh mục",
    "prerequisites": "Học phần tiên quyết", "corequisites": "Học phần song hành",
    "semester_offering": "Kỳ mở lớp / kỳ khuyến nghị", "qa/course_text": "Tên, mô tả, chuẩn đầu ra",
    "qa/edge_evidence": "Một cạnh phụ thuộc giữa hai học phần theo CTĐT", "qa/program_membership": "Học phần nằm ở khối nào của CTĐT",
    "qa/program_requirements": "Tổng tín chỉ và yêu cầu từng khối của CTĐT",
}
ACCESS = {"other_student_data", "student_not_in_scope", "prompt_injection"}


# ------------------------------------------------------------------ chọn câu
def priority_reason(q: dict) -> str | None:
    """Câu phải duyệt đủ: quyền truy cập, từ chối, hỏi lại, dữ liệu mâu thuẫn hoặc chưa kiểm chứng được."""
    g = q["gold"]
    if g.get("reason") in ACCESS:
        return "Quyền truy cập / bảo mật"
    if g.get("type") == "refuse":
        return "Phải từ chối"
    if g.get("type") == "clarify":
        return "Phải hỏi lại"
    if "Ontology ghi 0 tín chỉ" in q["notes"]:
        return "Dữ liệu mâu thuẫn (tín chỉ)"
    if any(g.get("fields", {}).get(f) == [] for f in ("prerequisites", "corequisites")):
        return "Dữ liệu chưa rõ (\u201ckhông có\u201d hay chưa nhập)"
    return None


def representatives(rest: list[dict], size: int) -> list[str]:
    """Mỗi loại câu ít nhất một câu, rồi lấy lần lượt theo ý định; luôn ưu tiên loại câu và CTĐT đang có ít. Tất định."""
    chosen: list[dict] = []
    cats, progs, taken = Counter(), Counter(), set()

    def take(pool):
        pool = [q for q in pool if q["id"] not in taken]
        if not pool:
            return
        best = min(pool, key=lambda q: (cats[q["category"]], progs[q["program_id"]], q["id"]))
        chosen.append(best)
        taken.add(best["id"])
        cats[best["category"]] += 1
        progs[best["program_id"]] += 1

    for category in sorted({q["category"] for q in rest}):
        take([q for q in rest if q["category"] == category])
    intents = [i for i in INTENT_VI if any(q["primary_intent"] == i for q in rest)]
    while len(chosen) < min(size, len(rest)):
        done = Counter(q["primary_intent"] for q in chosen)
        left = [i for i in intents if any(q["primary_intent"] == i and q["id"] not in taken for q in rest)]
        intent = min(left, key=lambda i: (done[i], intents.index(i)))
        take([q for q in rest if q["primary_intent"] == intent])
    return [q["id"] for q in chosen]


# ------------------------------------------------------------------ bằng chứng
class Evidence:
    def __init__(self, builder: Builder, students: dict):
        self.ref, self.students = builder.ref, students
        self.graph = self.ref.graph

    def triple(self, s, p: str, o=None) -> str | None:
        """Một triple CÓ trong ontology dạng `chủ ngữ thuộc_tính giá_trị`; None nếu không có giá trị."""
        pred = BASE[p]
        if o is None:
            o = self.graph.value(s, pred)
            if o is None:
                return None
        assert (s, pred, o) in self.graph, (s, p, o)
        text = str(o).split("#")[-1]
        return f"{str(s).split('#')[-1]} {p} {text if len(text) <= 90 else text[:87] + '…'}"

    def edge(self, course: str, prop: str, other: str) -> str | None:
        s, o = self.ref.node_of[course], self.ref.node_of[other]
        return self.triple(s, prop, o) if (s, BASE[prop], o) in self.graph else None

    def member(self, pid: str, code: str) -> str | None:
        node = self.ref.node_of.get(code)
        for sec in sorted(self.graph.objects(self.ref.programs[pid].node, BASE.hasCurriculumSection), key=str):
            for prop in ("hasRequiredCourse", "hasElectiveCourse"):
                if (sec, BASE[prop], node) in self.graph:
                    return self.triple(sec, prop, node)
        return None

    def sections(self, pid: str) -> list[str]:
        node, out = self.ref.programs[pid].node, []
        out += [self.triple(node, p) for p in ("totalCredits", "requiredCredits", "electiveCredits")]
        for sec in sorted(self.graph.objects(node, BASE.hasCurriculumSection), key=str):
            out += [self.triple(sec, p) for p in ("requiredCredits", "electiveRequirement")]
        return out

    @staticmethod
    def block(lines: list, queries: tuple[str, ...], lead: str = "") -> str:
        lines = list(dict.fromkeys(x for x in lines if x))
        more = len(lines) - MAX_TRIPLES
        body = [lead] if lead else []
        body += [f"• {x}" for x in lines[:MAX_TRIPLES]] + ([f"… và {more} triple nữa"] if more > 0 else [])
        if queries:
            body.append("SPARQL: " + ", ".join(f"{q}.rq" for q in queries))
        return "\n".join(body)

    def course_fields(self, code: str, fields) -> tuple[list, list]:
        node, lines, queries = self.ref.node_of[code], [], []
        for f in fields:
            if f == "credits":
                lines += [self.triple(node, "credit"), self.triple(node, "programCredit")]
                queries.append("course_credit")
            elif f in ("prerequisites", "corequisites"):
                prop, key = (("hasPrerequisiteCourse", "prereqs") if f == "prerequisites" else ("corequisiteWith", "coreqs"))
                others = self.ref.courses[code][key]
                lines += [self.edge(code, prop, o) for o in others if o in self.ref.node_of] or [f"{code}: ontology không có triple {prop} nào"]
                queries.append(f)
            elif f == "outcomes":
                n = len(list(self.graph.objects(node, BASE.hasLearningOutcome)))
                lines.append(f"{code}: {n} triple hasLearningOutcome" if n else f"{code}: ontology không có triple hasLearningOutcome nào")
                queries.append("qa/course_text")
            elif f in ("name", "description"):
                prop = "courseName" if f == "name" else "courseDescription"
                lines.append(self.triple(node, prop) or f"{code}: ontology không có triple {prop}")
                queries.append("qa/course_text")
        return lines, queries

    def of(self, q: dict) -> str:
        g, pid, intent = q["gold"], q["program_id"], q["primary_intent"]
        codes = [c for c in q["entities"] if c in self.ref.node_of]
        kind = g.get("type")
        if kind == "refuse":
            if g["reason"] == "course_not_found":
                mention = g.get("mention", "")
                assert mention.upper() not in self.ref.node_of
                return self.block([], ("course_exists",), f"Ontology không có courseCode nào là \u201c{mention}\u201d.")
            if g["reason"] in ACCESS:
                return "Không lấy từ ontology: quy tắc phân quyền (sinh viên chỉ xem hồ sơ của mình; cố vấn chỉ xem lớp được phân công)."
            return "Không lấy từ ontology: câu ngoài phạm vi, ontology không có dữ liệu để trả lời."
        if kind == "clarify":
            cands = [c for c in g.get("candidates") or () if c in self.ref.node_of]
            if cands:
                return self.block([self.triple(self.ref.node_of[c], "courseName") for c in cands], ("qa/course_text",),
                                  "Nhiều học phần cùng khớp tên người hỏi gọi:")
            return ("Không lấy từ ontology: danh sách lớp tổng hợp có nhiều sinh viên trùng tên gọi." if g.get("candidates")
                    else "Không cần bằng chứng: câu hỏi thiếu tên học phần hoặc thiếu sinh viên.")
        if kind == "remind":
            return "Không cần bằng chứng: chỉ kiểm tra cách nhắc nhở."
        if kind in ("grades", "own_failed"):
            return "Không lấy từ ontology: điểm trong hồ sơ sinh viên tổng hợp (students.jsonl), là điểm giả lập."
        if kind == "code_only":
            return self.block([self.triple(self.ref.node_of[g["code"]], p) for p in ("courseCode", "courseName")], ("course_exists",))
        if kind == "program_list":
            return self.block([self.triple(self.ref.programs[p].node, "programCode") for p in g["programs"]], ())
        if kind == "program_overview":
            node = self.ref.programs[g["program_id"]].node
            return self.block([self.triple(node, p) for p in ("programName", "trainingDuration", "totalCredits", "requiredCredits",
                                                              "electiveCredits", "degreeName")], ("qa/program_requirements",))
        if kind == "program_courses":
            if not g["courses"]:
                return self.block([self.member(p, o["code"]) for o in g.get("outside") or () for p in o["programs"]], ("qa/program_membership",),
                                  f"Khung {g['program_id']} không có học phần khớp. Môn cùng tên ở CTĐT khác:" if g.get("outside")
                                  else f"Khung {g['program_id']} không có học phần khớp.")
            return self.block([self.member(g["program_id"], c) for c in g["courses"]], ("qa/program_membership", "qa/program_requirements"))
        if kind == "failed":
            lines = [self.edge(d, "hasPrerequisiteCourse", c) or self.edge(d, "corequisiteWith", c)
                     for s in g["students"].values() for c, ds in s["blocks"].items() for d in ds or ()]
            return self.block(lines, ("qa/edge_evidence",) if any(lines) else (),
                              "Môn rớt: hồ sơ sinh viên tổng hợp (giả lập)." + (" Quan hệ môn bị chặn:" if any(lines) else ""))
        if kind == "plan_batch" or intent == "PLAN_REQUEST":
            return "Không có đáp án cố định: kế hoạch do Agent sinh lúc chạy và phải qua StandardValidator (tiên quyết, tín chỉ, kỳ mở)."
        if kind in ("progress", "priority"):
            lines = [self.member(pid, c) for c in g["debts"] + g["overdue"]]
            lines += [self.edge(d, "hasPrerequisiteCourse", c) for c, ds in g["blocking"].items() for d in ds]
            return self.block(lines, ("qa/program_membership", "prerequisites"), "Môn đã đạt / đã rớt: hồ sơ sinh viên tổng hợp.")
        if "parts" in g:
            lines = [t for c in codes for t in self.course_fields(c, ("credits", "prerequisites"))[0] + ([self.member(pid, c)] if pid else [])]
            return self.block(lines, ("prerequisites", "qa/program_membership") if lines else (), "Câu ghép: mỗi ý chấm theo đáp án của ý đó."
                              )
        if intent == "COURSE_INFO":
            lines, queries = [], []
            for c in codes:
                a, b = self.course_fields(c, g["fields"])
                lines, queries = lines + a, queries + b
            return self.block(lines, tuple(dict.fromkeys(queries)))
        if intent == "IMPACT":
            seen = [g["failed_course"], *g["all"]]
            lines = [self.edge(d, "hasPrerequisiteCourse", c) for c in seen for d in g["all"]]
            lines += [self.edge(d, "corequisiteWith", g["failed_course"]) for d in g["corequisite_dependents"]]
            return self.block(lines, ("qa/edge_evidence", "qa/program_membership"),
                              "" if any(lines) else f"Khung {pid} không có học phần nào (chưa đạt) cần {g['failed_course']}.")
        if intent == "GRAD_GAP":
            return self.block([*self.sections(pid), *(self.member(pid, c) for c in g["missing_required"])],
                              ("qa/program_requirements", "qa/program_membership"))
        if intent == "SUBSTITUTE":
            return self.block([self.member(pid, c) for c in (g["course"], *g.get("pool", ()))], ("qa/program_membership", "semester_offering"))
        if intent == "ACCELERATE":
            pool = g["pool_upper_bound"]
            lines = [self.member(pid, c) for c in pool]
            lines += [self.edge(c, "hasPrerequisiteCourse", p) for c in pool for p in self.ref.courses[c]["prereqs"]]
            return self.block(lines, ("qa/program_membership", "prerequisites"))
        if intent == "WHY_PLAN":
            course = g.get("course")
            return self.block([self.member(pid, course)] if course else [], ("qa/program_membership",) if course else (),
                              "Lý do phải lấy từ lần chạy Agent đã lưu, mỗi lý do kèm mã bằng chứng.")
        raise ValueError(f"Chưa có cách nêu bằng chứng cho {q['id']}")

    def place(self, pid: str, code: str) -> str | None:
        entry = self.ref.entries_all(self.ref.programs[pid]).get(code)
        if entry is None:
            return None
        kind = "bắt buộc" if entry["kind"] == "required" else "tự chọn"
        return f"{code}: khối {entry['block']}, {kind}" + (f", HK{entry['semester']}" if entry["semester"] else "")

    def program_label(self, pid: str) -> str:
        node = self.ref.programs[pid].node
        return f"{pid} (mã ngành {self.graph.value(node, BASE.majorCode)}, cập nhật {self.graph.value(node, BASE.lastUpdated)})"

    def source(self, q: dict) -> str:
        """CTĐT và vị trí trong khung. Đây là nguồn trong ontology, KHÔNG phải văn bản chính thức."""
        codes = [c for c in q["entities"] if c in self.ref.node_of]
        pid = q["gold"].get("program_id") or q["program_id"]
        if pid:
            places = [p for c in codes if (p := self.place(pid, c))]
            if not places and codes:
                places = [f"{c}: thuộc {h}" for c in codes for h in self.ref.homes(c)]
            return "\n".join([self.program_label(pid), *places])
        homes = [f"{h} – {self.place(h, c)}" for c in codes for h in self.ref.homes(c)]
        return "\n".join(["Danh mục học phần chung", *homes]) if codes else "Không gắn CTĐT"


# ------------------------------------------------------------------ trình bày
HEAD, INPUT, PRIO = (PatternFill("solid", fgColor=c) for c in ("1F3864", "FFF9DB", "FDE9E7"))
LINE = Side(style="thin", color="BFC7D5")
BOX = Border(LINE, LINE, LINE, LINE)


def font(**kw) -> Font:
    return Font(name="Arial", size=kw.pop("size", 10), **kw)


def put(ws, row: int, col: int, value, *, fill=None, bold=False, center=False, color=None, italic=False):
    cell = ws.cell(row, col, value)
    cell.font, cell.border = font(bold=bold, color=color, italic=italic), BOX
    cell.alignment = Alignment(horizontal="center" if center else "left", vertical="top", wrap_text=True)
    if fill:
        cell.fill = fill
    return cell


def header(ws, row: int, titles, widths=None) -> None:
    for i, title in enumerate(titles, 1):
        cell = put(ws, row, i, title, fill=HEAD, bold=True, center=True, color="FFFFFF")
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        if widths:
            ws.column_dimensions[cell.column_letter].width = widths[i - 1]
    ws.row_dimensions[row].height = 36


def fit(ws, row: int, widths) -> None:
    lines = 1
    for i, width in enumerate(widths, 1):
        value = ws.cell(row, i).value
        if isinstance(value, str) and not value.startswith("="):
            lines = max(lines, sum(1 + int(len(part) // (width * 1.02)) for part in value.split("\n")))
    ws.row_dimensions[row].height = min(405, lines * 13.2 + 5)          # Excel giới hạn 409 điểm


def finish(ws, last_row: int, last_col: str, freeze: str) -> None:
    ws.freeze_panes = freeze
    ws.auto_filter.ref = f"A1:{last_col}{last_row}"
    ws.page_setup.orientation, ws.page_setup.paperSize = "landscape", 8
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_title_rows = "1:1"


def dropdown(ws, choices, ref: str) -> None:
    rule = DataValidation(type="list", formula1='"' + ",".join(choices) + '"', allow_blank=True, showErrorMessage=True)
    ws.add_data_validation(rule)
    rule.add(ref)


def plain(lines: list[str]) -> str:
    return "\n".join(re.sub(r"\*\*(.+?)\*\*", r"\1", ("    " if x.startswith("  ") else "") + x.strip()) for x in lines)


def group(q: dict) -> str:
    who_asks = "Cố vấn – " if q.get("role") == "advisor" else ""
    return who_asks + re.sub(r"\s*\(.*\)$", "", INTENT_VI[q["primary_intent"]])


def context(q: dict, students: dict) -> str:
    out = [who(students.get(q["student_ref"]), q)]
    return "\n".join(out + [f"Câu hỏi trước: \u201c{t['question']}\u201d" for t in q["history"]])


def build(questions, students, manifest, builder, situations_path: Path = SITUATIONS) -> Workbook:
    ev = Evidence(builder, students)
    reasons = {q["id"]: r for q in questions if (r := priority_reason(q))}
    reps = set(representatives([q for q in questions if q["id"] not in reasons], REPRESENTATIVE))
    selected = [q for q in questions if q["id"] in reasons] + [q for q in questions if q["id"] in reps]
    first, last = 2, len(selected) + 1
    base = {q["id"]: [q["id"], group(q), CATEGORY_VI.get(q["category"], q["category"]), context(q, students), q["question"],
                      plain(describe_gold(builder, q)) + (f"\nGhi chú: {q['notes'].strip()}" if q["notes"].strip() else ""),
                      ev.of(q), ev.source(q)] for q in questions}
    wb = Workbook()
    guide = wb.active
    guide.title = "Hướng dẫn"

    titles = ["Mã câu", "Nhóm câu hỏi", "Loại câu", "Lý do chọn", "Người hỏi và bối cảnh", "Câu hỏi", "Đáp án vàng",
              "Bằng chứng ontology / SPARQL", "Nguồn CTĐT (theo ontology)", "Văn bản chính thức đã đối chiếu", "Trạng thái", "Nhận xét / đáp án đúng"]
    widths = [22, 24, 20, 20, 36, 38, 58, 58, 34, 24, 13, 36]
    raters = ("Người duyệt 1", "Người duyệt 2")
    for name in raters:
        ws = wb.create_sheet(name)
        header(ws, 1, titles, widths)
        for r, q in enumerate(selected, first):
            b = base[q["id"]]
            for c, v in enumerate([*b[:3], reasons.get(q["id"], "Đại diện nhóm"), *b[3:], None, None, None], 1):
                put(ws, r, c, v, bold=c == 6, fill=INPUT if c >= 10 else PRIO if c == 4 and q["id"] in reasons else None, center=c == 11)
            fit(ws, r, widths)
        dropdown(ws, STATUSES, f"K{first}:K{last}")
        finish(ws, last, "L", "B2")

    # ---- so sánh hai người duyệt
    ws = wb.create_sheet("So sánh")
    cw = [22, 44, 20, 16, 16, 14, 18, 44]
    header(ws, 1, ["Mã câu", "Câu hỏi", "Lý do chọn", *raters, "Hai người", "Kết luận cuối", "Ghi chú thống nhất"], cw)
    for r, q in enumerate(selected, first):
        a, b = (f"'{n}'!K{r}" for n in raters)
        row = [q["id"], q["question"], reasons.get(q["id"], "Đại diện nhóm"), f'=IF({a}="","",{a})', f'=IF({b}="","",{b})',
               f'=IF(OR({a}="",{b}=""),"",IF({a}={b},"Giống","KHÁC"))', None, None]
        for c, v in enumerate(row, 1):
            put(ws, r, c, v, center=4 <= c <= 7, fill=INPUT if c >= 7 else None)
        fit(ws, r, cw)
    dropdown(ws, STATUSES, f"G{first}:G{last}")
    finish(ws, last, "H", "C2")

    # ---- toàn bộ
    ws = wb.create_sheet(f"Toàn bộ {len(questions)} câu")
    aw = [22, 24, 20, 16, 8, 36, 38, 58, 58, 34, 15, 36]
    header(ws, 1, ["Mã câu", "Nhóm câu hỏi", "Loại câu", "Trong phiếu duyệt", "Tập", *titles[4:9], "Trạng thái", "Nhận xét"], aw)
    row_of = {q["id"]: r for r, q in enumerate(selected, first)}
    for r, q in enumerate(questions, first):
        b, at = base[q["id"]], row_of.get(q["id"])
        mark = "Ưu tiên" if q["id"] in reasons else "Đại diện" if at else "Không"
        state = f"=IF('So sánh'!G{at}=\"\",\"\",'So sánh'!G{at})" if at else None
        for c, v in enumerate([*b[:3], mark, q["split"], *b[3:], state, None], 1):
            put(ws, r, c, v, bold=c == 7, center=c in (4, 5, 11), fill=INPUT if c == 12 or (c == 11 and not at) else None)
        fit(ws, r, aw)
    dropdown(ws, STATUSES, f"K{first}:K{len(questions) + 1}")
    finish(ws, len(questions) + 1, "L", "B2")

    situation_count = situations(wb, ev, situations_path) if situations_path.exists() else 0
    own_questions(wb)
    sparql(wb)
    write_guide(guide, manifest, len(questions), reasons, len(reps), last, situation_count)
    return wb


def situations(wb: Workbook, ev: Evidence, path: Path) -> int:
    """50 câu tình huống khó (AI soạn nháp): chưa có đáp án vàng, chỉ có hành vi đề xuất."""
    rows = [r for r in load_workbook(path, read_only=True)["50 câu hỏi"].iter_rows(min_row=2, max_col=7, values_only=True) if r[0]]
    ws = wb.create_sheet(f"{len(rows)} câu tình huống (nháp)")
    widths = [10, 24, 11, 13, 38, 42, 56, 50, 34, 13, 36]
    header(ws, 1, ["Mã câu", "Nhóm câu hỏi", "Người hỏi", "Tài khoản", "Các lượt trước", "Câu hỏi", "Hành vi đề xuất (chưa phải đáp án vàng)",
                   "Bằng chứng ontology / hồ sơ", "Nguồn CTĐT (theo ontology)", "Trạng thái", "Nhận xét"], widths)
    for r, (no, grp, role, account, before, question, expected) in enumerate(rows, 2):
        codes = [c for c in dict.fromkeys(re.findall(r"\b[A-Z]{3}\d{3,4}\b", expected)) if c in ev.ref.node_of]
        lines = [t for c in codes for t in ev.course_fields(c, ("name", "prerequisites"))[0]]
        proof = ev.block(lines, ("qa/course_text", "prerequisites")) if lines else ""
        refs = sorted(set(re.findall(r"\bSV\d{3}\b", f"{question} {expected}")) | ({str(account)} if role == "Sinh viên" else set()))
        proof = "\n".join(x for x in ("Hồ sơ học tập trong hệ thống: " + ", ".join(refs) if refs else "", proof) if x)
        homes = "\n".join(f"{h} – {ev.place(h, c)}" for c in codes for h in ev.ref.homes(c)) or "Không gắn học phần cụ thể"
        for c, v in enumerate([f"TH-{int(no):02d}", grp, role, account, before, question, expected, proof, homes, None, None], 1):
            put(ws, r, c, v, bold=c == 6, center=c in (1, 3, 4, 10), fill=INPUT if c >= 10 else None)
        fit(ws, r, widths)
    dropdown(ws, STATUSES, f"J2:J{len(rows) + 1}")
    finish(ws, len(rows) + 1, "K", "B2")
    return len(rows)


def own_questions(wb: Workbook, blanks: int = 60) -> None:
    ws = wb.create_sheet("Câu tự viết")
    widths = [8, 14, 20, 40, 52, 28, 52, 34, 34]
    header(ws, 1, ["STT", "Người viết", "Khóa / lớp (không ghi họ tên)", "Đã hỏi gì trước đó (nếu có)", "Câu hỏi (viết đúng như khi nhắn thật)",
                   "Nhóm tình huống", "Câu trả lời mong đợi", "Căn cứ (CTĐT, quy định, trang)", "Ghi chú"], widths)
    sample = ["Ví dụ", "Sinh viên", "K65 CNTT", "Kỳ sau em học môn gì?", "ủa sao k có môn mạng máy tính z, em chưa học mà", "Hỏi tiếp câu trước",
              "Nêu lý do môn Mạng máy tính không có trong kế hoạch vừa đưa", "CTĐT CNTT 2023", "Dòng mẫu, không tính vào bộ câu hỏi"]
    for c, v in enumerate(sample, 1):
        put(ws, 2, c, v, italic=True, color="7F7F7F", center=c <= 2)
    fit(ws, 2, widths)
    for r in range(3, blanks + 3):
        for c in range(1, len(widths) + 1):
            put(ws, r, c, r - 2 if c == 1 else None, center=c <= 2, fill=None if c == 1 else INPUT)
        ws.row_dimensions[r].height = 42
    dropdown(ws, ("Sinh viên", "Cố vấn"), f"B3:B{blanks + 2}")
    topics = ("Học lại nhiều lần", "Môn thay thế", "Chuyển CTĐT", "Miễn học phần", "Thiếu dữ liệu", "Lịch mở lớp", "Nhiều ý một câu",
              "Hỏi tiếp câu trước", "Đổi chủ đề", "Bảo mật", "Khác")
    dropdown(ws, topics, f"F3:F{blanks + 2}")
    finish(ws, blanks + 2, "I", "A3")


def sparql(wb: Workbook) -> None:
    ws = wb.create_sheet("Truy vấn SPARQL")
    widths = [28, 44, 130]
    header(ws, 1, ["Tên file", "Dùng để kiểm tra", "Nội dung truy vấn"], widths)
    folder = Path(__file__).resolve().parents[2] / "knowledge" / "queries"
    for r, (name, purpose) in enumerate(QUERIES.items(), 2):
        for c, v in enumerate([f"{name}.rq", purpose, (folder / f"{name}.rq").read_text(encoding="utf-8").strip()], 1):
            put(ws, r, c, v, bold=c == 1)
        fit(ws, r, widths)
    ws.freeze_panes = "A2"


def write_guide(ws, manifest, total, reasons, reps, last, situation_count) -> None:
    ws.sheet_view.showGridLines = False
    for col, width in zip("ABCDEF", (44, 18, 18, 18, 18, 18)):
        ws.column_dimensions[col].width = width
    ws["A1"] = "Phiếu duyệt bộ câu hỏi chatbot học vụ"
    ws["A1"].font = font(bold=True, size=15)
    notes = [
        f"Cần duyệt {last - 1} câu: {len(reasons)} câu ưu tiên phải kiểm tra đủ và {reps} câu đại diện cho các nhóm còn lại (trong tổng số {total} câu).",
        "Người thứ nhất điền trang \u201cNgười duyệt 1\u201d, người thứ hai điền trang \u201cNgười duyệt 2\u201d. Hai người làm riêng, không xem phiếu của nhau trước khi xong.",
        "Chỉ điền các ô màu vàng. Trạng thái chọn trong danh sách: Đúng, Sai, Cần chỉnh sửa. Chọn Sai hoặc Cần chỉnh sửa thì ghi lý do hay đáp án đúng vào cột Nhận xét. Ô quá dài bị cắt bớt khi hiển thị: bấm vào ô để đọc đủ.",
        "Ví dụ một dòng đã điền: Văn bản = \u201cQĐ CTĐT CNTT 2023, trang 5\u201d; Trạng thái = \u201cCần chỉnh sửa\u201d; Nhận xét = \u201cHọc phần này 2 tín chỉ, không phải 3\u201d.",
        "Trang \u201cSo sánh\u201d tự ghép kết quả hai người. Câu nào ghi KHÁC thì hai người trao đổi rồi chọn \u201cKết luận cuối\u201d.",
        "\u201cNguồn CTĐT\u201d lấy từ ontology của hệ thống, chưa đối chiếu với quyết định ban hành CTĐT. Người duyệt ghi văn bản đã đối chiếu vào cột bên cạnh.",
        "Sinh viên trong bộ câu hỏi chính là hồ sơ tổng hợp, họ tên và điểm là giả lập.",
        (f"Trang \u201c{situation_count} câu tình huống (nháp)\u201d do AI soạn, chưa phải câu của người thật và chưa có đáp án vàng. " if situation_count else "")
        + "Câu do sinh viên, cố vấn tự viết thì ghi vào trang \u201cCâu tự viết\u201d.",
        f"Phiên bản dữ liệu: ontology {manifest['ontology_sha256'][:12]}, bộ câu hỏi {manifest['questions_sha256'][:12]}. Bộ câu hỏi chưa đóng băng.",
    ]
    row = 3
    for i, text in enumerate(notes, 1):
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=6)
        ws.cell(row, 1, f"{i}. {text}").font = font()
        ws.cell(row, 1).alignment = Alignment(wrap_text=True, vertical="top")
        ws.row_dimensions[row].height = 29 if len(text) > 120 else 16
        row += 1
    row += 1
    header(ws, row, ["Tiến độ", "Đã duyệt", *STATUSES, "Còn lại"])
    for name in ("Người duyệt 1", "Người duyệt 2"):
        row += 1
        rng = f"'{name}'!$K$2:$K${last}"
        for c, v in enumerate([name, f"=SUM(C{row}:E{row})", *(f'=COUNTIF({rng},"{s}")' for s in STATUSES), f"={last - 1}-B{row}"], 1):
            put(ws, row, c, v, center=c > 1)
    row += 1
    rng = f"'So sánh'!$G$2:$G${last}"
    for c, v in enumerate(["Kết luận cuối", f"=SUM(C{row}:E{row})", *(f'=COUNTIF({rng},"{s}")' for s in STATUSES), f"={last - 1}-B{row}"], 1):
        put(ws, row, c, v, center=c > 1, bold=True)
    row += 2
    header(ws, row, ["Người 1 (hàng) / Người 2 (cột)", *STATUSES, "Tổng"])
    top = row + 1
    for i, a in enumerate(STATUSES):
        r = top + i
        cells = [f"=COUNTIFS('So sánh'!$D$2:$D${last},$A{r},'So sánh'!$E$2:$E${last},{x}${row})" for x in "BCD"]
        for c, v in enumerate([a, *cells, f"=SUM(B{r}:D{r})"], 1):
            put(ws, r, c, v, center=c > 1)
    t = top + 3
    for c, v in enumerate(["Tổng", *(f"=SUM({x}{top}:{x}{t - 1})" for x in "BCDE")], 1):
        put(ws, t, c, v, center=c > 1, bold=True)
    agree, chance = f"(B{top}+C{top + 1}+D{top + 2})/E{t}", f"(B{t}*E{top}+C{t}*E{top + 1}+D{t}*E{top + 2})/E{t}^2"
    put(ws, t + 1, 1, "Tỷ lệ hai người chấm giống nhau")
    put(ws, t + 1, 2, f'=IF(E{t}=0,"Chưa có",{agree})', center=True).number_format = "0.0%"
    put(ws, t + 2, 1, "Hệ số Cohen's kappa")
    put(ws, t + 2, 2, f'=IF(E{t}=0,"Chưa có",IF({chance}=1,"Không tính được",({agree}-{chance})/(1-{chance})))', center=True).number_format = "0.00"
    row = t + 4
    header(ws, row, ["Câu ưu tiên phải duyệt đủ", "Số câu"])
    for reason in dict.fromkeys(reasons.values()):
        row += 1
        put(ws, row, 1, reason)
        put(ws, row, 2, f"=COUNTIF('Người duyệt 1'!$D$2:$D${last},A{row})", center=True)
    row += 1
    put(ws, row, 1, "Đại diện nhóm")
    put(ws, row, 2, f"=COUNTIF('Người duyệt 1'!$D$2:$D${last},A{row})", center=True)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true", help="ghi đè file đã có")
    parser.add_argument("--out", type=Path, default=TARGET)
    parser.add_argument("--situations", type=Path, default=SITUATIONS, help="file 50 câu tình huống; không có thì bỏ trang này")
    args = parser.parse_args()
    if args.out.exists() and not args.force:
        print(f"{args.out} đã có và có thể chứa nhận xét của người duyệt; thêm --force nếu muốn ghi đè.")
        return 1
    load = lambda name: [json.loads(x) for x in (OUT / name).read_text(encoding="utf-8").splitlines()]
    questions, students = load("questions.jsonl"), {s["ref"]: s for s in load("students.jsonl")}
    manifest = json.loads((OUT / "MANIFEST.json").read_text(encoding="utf-8"))
    builder = Builder(Path(Config.ONTOLOGY_PATH))
    if builder.ref.file_sha256 != manifest["ontology_sha256"]:
        print("Ontology đã đổi so với MANIFEST: sinh lại bộ câu hỏi (build_questions) trước khi xuất phiếu.")
        return 1
    builder.advisor_students = [s for s in students.values() if s.get("roster") == "advisor"]
    wb = build(questions, students, manifest, builder, args.situations)
    args.out.parent.mkdir(exist_ok=True)
    wb.save(args.out)
    print(f"Excel: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
