"""Xuất phiếu duyệt bộ câu hỏi (PDF) cho cố vấn / giảng viên.

  python -m experiments.qa_benchmark.export_review_pdf                 # -> experiments/qa_benchmark/review/phieu_duyet_bo_cau_hoi.pdf
  python -m experiments.qa_benchmark.export_review_pdf --html-only     # chỉ sinh HTML

Đọc questions.jsonl / students.jsonl / MANIFEST.json đã sinh, in đáp án vàng dạng đọc được (describe_gold), kèm ô duyệt.
PDF được in bằng Chrome/Chromium headless (không cần thư viện Python thêm); không tìm thấy trình duyệt thì chỉ sinh HTML.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import subprocess
from collections import Counter
from datetime import date
from pathlib import Path

from backend.app.config import Config

from . import chat_cases
from .build_questions import ALIASES_PATH, OUT, Builder, describe_gold

REVIEW_DIR = OUT / "review"
INTENT_VI = {
    "COURSE_INFO": "Thông tin học phần (tín chỉ, tiên quyết, song hành, mô tả, chuẩn đầu ra)",
    "IMPACT": "Rớt một môn thì ảnh hưởng những môn nào",
    "GRAD_GAP": "Còn thiếu gì để tốt nghiệp",
    "SUBSTITUTE": "Thay môn tự chọn bằng môn khác",
    "ACCELERATE": "Học vượt",
    "WHY_PLAN": "Vì sao hệ thống đề xuất kế hoạch",
    "PLAN_REQUEST": "Yêu cầu lập kế hoạch học kỳ sau",
    "OUT_OF_SCOPE": "Ngoài phạm vi (phải từ chối)",
    "FAILED_COURSES": "Đã rớt những môn nào",
    "PROGRAM_INFO": "Hỏi về chương trình đào tạo (gồm môn gì, bao nhiêu môn, khối kiến thức, môn ngoài CTĐT)",
    "GRADE": "Hỏi điểm học phần, bảng điểm, điểm trung bình tích lũy",
    "POLITENESS": "Nhắc nhở khi dùng từ ngữ khiếm nhã",
}
ADVISOR_SECTION = "Câu hỏi của cố vấn học tập (về sinh viên lớp mình phụ trách)"
CATEGORY_VI = {
    "standard": "Câu chuẩn", "natural": "Văn nói", "no_diacritics": "Không dấu", "typo": "Sai chính tả (phần câu hỏi)",
    "short": "Câu rất ngắn", "by_code": "Hỏi bằng mã học phần", "with_student": "Theo CTĐT của sinh viên",
    "course_specific": "Hỏi về một môn trong kế hoạch", "missing_data": "Đề cương còn trống", "ambiguous_name": "Tên trùng nhiều môn",
    "missing_entity": "Không nêu tên môn", "unknown_course": "Môn không tồn tại", "context_pronoun": "Hỏi tiếp \u201cmôn đó\u201d",
    "entity_typo": "Sai chính tả trong tên môn", "compound": "Câu ghép nhiều ý", "out_of_scope": "Ngoài phạm vi",
    "abbreviation": "Tên viết tắt",
    "program_own": "CTĐT của mình: lọc theo khối / loại / học kỳ / tên", "program_no_diacritics": "CTĐT của mình, không dấu",
    "program_overview": "Tổng quan CTĐT", "program_other": "CTĐT khác (không phải của mình)", "program_list": "Danh sách CTĐT",
    "outside_program": "Học phần ngoài CTĐT của mình", "progress": "Có bị trễ tiến độ không", "priority": "Cần học gấp môn nào",
    "shorten_with_debts": "Rút ngắn thời gian học khi đang nợ môn", "why_must": "Vì sao phải học môn X",
    "partial_name": "Gọi tên môn không đầy đủ (\u201cmôn an toàn\u201d)",
    "advisor_id": "Cố vấn: nêu mã sinh viên", "advisor_name": "Cố vấn: nêu họ tên", "advisor_plain": "Cố vấn: họ tên không dấu",
    "advisor_given": "Cố vấn: gọi tên (em …)", "advisor_compound": "Cố vấn: câu ghép", "advisor_context": "Cố vấn: hỏi tiếp \u201csinh viên đó\u201d",
    "advisor_many": "Cố vấn: nhiều sinh viên", "advisor_class": "Cố vấn: cả lớp", "advisor_out_of_scope": "Cố vấn: sinh viên lớp khác",
    "advisor_ambiguous": "Cố vấn: tên trùng nhiều sinh viên", "advisor_missing": "Cố vấn: không nêu sinh viên",
    **chat_cases.CATEGORY_VI,
}
ORDER = list(INTENT_VI)
# Nhóm câu bổ sung (2026-12) từ các trường hợp sinh viên hỏi thật lúc thử chatbot: in nhãn "MỚI" để thầy/cô duyệt riêng.
NEW_CATEGORIES = {"program_own", "program_no_diacritics", "program_overview", "program_other", "program_list", "outside_program",
                  "progress", "priority", "shorten_with_debts", "why_must", "partial_name"} | chat_cases.CATEGORIES


def inline(text: str) -> str:
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", html.escape(text))


def bullets(lines: list[str]) -> str:
    """Danh sách markdown hai cấp ("- " và "  - ") -> HTML. Danh sách con toàn mục ngắn (danh sách môn) in hai cột."""
    out, open_sub = ["<ul class='gold'>"], False
    sub_items = [line for line in lines if line.startswith("  - ")]
    sub_class = "sub cols" if sub_items and max(len(x) for x in sub_items) <= 90 else "sub"
    for line in lines:
        sub = line.startswith("  - ")
        text = inline(line.strip()[2:] if line.strip().startswith("- ") else line.strip())
        if sub and not open_sub:
            out.append(f"<ul class='{sub_class}'>")
            open_sub = True
        elif not sub and open_sub:
            out.append("</ul></li>")
            open_sub = False
        elif not sub and len(out) > 1:
            out.append("</li>")
        out.append(f"<li>{text}" if not sub else f"<li>{text}</li>")
    out.append("</ul></li></ul>" if open_sub else "</li></ul>")
    return "".join(out)


def who(student: dict | None, record: dict | None = None) -> str:
    if record is not None and record.get("role") == "advisor":
        return (f"Cố vấn phụ trách lớp {', '.join(record['advisor_classes'])} hỏi (danh sách lớp tổng hợp: họ tên, mã số và lịch sử "
                "rớt môn là giả lập)")
    if not student:
        return "Không gắn sinh viên (hỏi theo danh mục học phần chung)"
    spec = f", chuyên ngành {student['specialization']}" if student["specialization"] else ""
    status = "đúng tiến độ"
    if student.get("course_grades"):
        status += "; điểm và GPA là giả lập"
    if student.get("profile"):
        names = lambda codes: ", ".join(codes) or "không có"
        status = (f"chậm tiến độ: chưa học {names(student['not_taken'])}"
                  + (f"; đã rớt {names(student['failed_courses'])}" if student.get("failed_courses") else ""))
    return (f"Sinh viên tổng hợp: CTĐT {student['program_id']}{spec}, lớp {student['academic_class']}, "
            f"đã học xong kỳ {student['current_semester']}, {status} ({len(student['passed_courses'])} học phần đã đạt)")


CSS = """
@page { size: A4; margin: 16mm 14mm 18mm 14mm;
  @bottom-center { content: "Trang " counter(page) " / " counter(pages); font: 9pt Arial, sans-serif; color: #555; } }
body { font: 10.5pt/1.4 Arial, "Helvetica Neue", sans-serif; color: #111; }
h1 { font-size: 18pt; margin: 0 0 4mm; } h2 { font-size: 13.5pt; margin: 7mm 0 3mm; border-bottom: 1.5px solid #333; padding-bottom: 1mm; }
h2.intent { break-before: page; }
table { border-collapse: collapse; width: 100%; margin: 2mm 0 4mm; font-size: 9.5pt; }
th, td { border: 1px solid #999; padding: 1.2mm 2mm; text-align: left; vertical-align: top; } th { background: #eee; }
td.n { text-align: right; width: 18mm; }
.q { border: 1px solid #bbb; border-radius: 2mm; padding: 2.5mm 3.5mm; margin: 0 0 3.5mm; break-inside: avoid; }
.q .head { font-size: 9pt; color: #444; display: flex; justify-content: space-between; gap: 3mm; }
.q .id { font-weight: bold; color: #000; }
.q .text { font-size: 11.5pt; font-weight: bold; margin: 1.5mm 0; }
.q .ctx { font-size: 9pt; color: #333; margin: 0 0 1mm; }
.q .label { font-size: 9pt; font-weight: bold; margin-top: 1mm; }
ul.gold { margin: 0.5mm 0 0 4mm; padding-left: 3mm; } ul.sub { margin: 0; padding-left: 4mm; font-size: 9pt; } ul.cols { columns: 2; column-gap: 6mm; }
ul.sub li { break-inside: avoid; }
.check { margin-top: 2mm; font-size: 9.5pt; display: flex; gap: 6mm; align-items: center; }
.box { display: inline-block; width: 3.6mm; height: 3.6mm; border: 1.2px solid #000; vertical-align: -0.6mm; margin-right: 1mm; }
.comment { border-bottom: 1px dotted #777; height: 6mm; margin-top: 1mm; font-size: 9pt; color: #666; }
.note { font-size: 9pt; color: #333; font-style: italic; }
.flag { font-size: 9.5pt; font-weight: bold; color: #a00; border: 1.5px solid #a00; padding: 1mm 2mm; margin-top: 1mm; }
.lead p { margin: 1.5mm 0; } b.new { color: #fff; background: #1d4ed8; padding: 0 1.5mm; border-radius: 1mm; } .sign td { height: 16mm; }
"""


def build_html(builder: Builder, questions: list[dict], students: dict, manifest: dict) -> str:
    advisor_rows = [q for q in questions if q.get("role") == "advisor"]
    by_intent = Counter(q["primary_intent"] for q in questions if q.get("role") != "advisor")
    by_cat = Counter(q["category"] for q in questions)
    refuse = sum(q["should_refuse"] for q in questions)
    clarify = sum(1 for q in questions if q["gold"].get("type") == "clarify")
    flagged = sum("CẦN CỐ VẤN QUYẾT ĐỊNH" in q["notes"] for q in questions)
    new = sum(q["category"] in NEW_CATEGORIES for q in questions)
    parts = [f"<!DOCTYPE html><html lang='vi'><head><meta charset='utf-8'><title>Phiếu duyệt bộ câu hỏi chatbot</title><style>{CSS}</style></head><body>"]
    parts.append("<h1>Phiếu duyệt bộ câu hỏi kiểm thử<br>Chatbot hỏi đáp học vụ dựa trên ontology</h1>")
    parts.append("<div class='lead'>"
                 f"<p><b>Số câu:</b> {len(questions)} &nbsp;·&nbsp; <b>CTĐT:</b> {', '.join(manifest['programs'])} &nbsp;·&nbsp; "
                 f"<b>Ngày xuất:</b> {date.today():%d/%m/%Y}</p>"
                 f"<p><b>Phiên bản dữ liệu:</b> ontology <code>{manifest['ontology_sha256'][:12]}</code>, bộ câu hỏi "
                 f"<code>{manifest['questions_sha256'][:12]}</code>. Đáp án vàng được tính tự động từ ontology bằng một bộ đọc độc lập "
                 "với chatbot; phiếu này để thầy/cô xác nhận đáp án đúng với chương trình đào tạo.</p>"
                 "<p><b>Cách duyệt mỗi câu:</b></p><ol>"
                 "<li><b>Câu hỏi hợp lý:</b> là câu một sinh viên có thể hỏi thật (kể cả văn nói, không dấu, sai chính tả có chủ ý).</li>"
                 "<li><b>Đáp án đúng:</b> đáp án vàng đúng với CTĐT. Với câu ngoài phạm vi hoặc mơ hồ, đáp án đúng là "
                 "<i>từ chối</i> hoặc <i>hỏi lại</i>, không phải trả lời.</li>"
                 "<li>Nếu sai, đánh dấu <b>Sai</b> và ghi ngắn lý do / đáp án đúng ở dòng nhận xét.</li></ol>"
                 "<p>Sinh viên trong câu hỏi là <b>hồ sơ tổng hợp</b> (không phải sinh viên thật), học đúng tiến độ theo khung CTĐT; "
                 "riêng câu hỏi trễ tiến độ / học gấp có hồ sơ chậm tiến độ (ghi rõ môn chưa học, môn đã rớt). "
                 "Danh sách môn dài được in theo hai cột.</p>"
                 + (f"<p><b>Câu có nhãn MỚI</b> ({new} câu): nhóm bổ sung từ các lần thử chatbot: hỏi về chương trình đào tạo, "
                    "có bị trễ tiến độ không, cần học gấp môn nào, rút ngắn thời gian khi đang nợ môn, vì sao phải học môn X, "
                    "gọi tên môn không đầy đủ, học phần ngoài CTĐT của mình, hỏi tiếp dựa vào câu trước, chỉ hỏi mã học phần, "
                    "hỏi điểm (sinh viên và cố vấn), từ ngữ khiếm nhã.</p>" if new else "")
                 + (f"<p><b>Câu có khung đỏ</b> ({flagged} câu): dữ liệu ontology và quy tắc trong code của hệ thống khác nhau, "
                    "cần thầy/cô cho biết đáp án đúng.</p>" if flagged else "") + "</div>")
    parts.append("<h2>Phân bố</h2><table><tr><th>Nhóm câu hỏi</th><th class='n'>Số câu</th></tr>"
                 + "".join(f"<tr><td>{html.escape(INTENT_VI[i])}</td><td class='n'>{by_intent[i]}</td></tr>" for i in ORDER if by_intent[i])
                 + (f"<tr><td>{html.escape(ADVISOR_SECTION)}</td><td class='n'>{len(advisor_rows)}</td></tr>" if advisor_rows else "")
                 + f"</table><p>Trong đó: {refuse} câu phải từ chối, {clarify} câu phải hỏi lại.</p>")
    parts.append("<table><tr><th>Loại câu</th><th class='n'>Số câu</th><th>Loại câu</th><th class='n'>Số câu</th></tr>")
    cats = sorted(by_cat.items(), key=lambda kv: -kv[1])
    for i in range(0, len(cats), 2):
        row = cats[i:i + 2] + [("", "")] * (2 - len(cats[i:i + 2]))
        parts.append("<tr>" + "".join(f"<td>{html.escape(CATEGORY_VI.get(c, c))}</td><td class='n'>{n}</td>" for c, n in row) + "</tr>")
    parts.append("</table>")
    parts.append("<h2>Tổng kết duyệt</h2><table class='sign'><tr><th>Người duyệt</th><th>Số câu đúng / tổng</th><th>Ngày</th><th>Chữ ký</th></tr>"
                 "<tr><td></td><td>&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;/ " + str(len(questions)) + "</td><td></td><td></td></tr></table>")

    sections = [(INTENT_VI[i], [q for q in questions if q["primary_intent"] == i and q.get("role") != "advisor"]) for i in ORDER]
    sections.append((ADVISOR_SECTION, advisor_rows))
    for title, rows in sections:
        if not rows:
            continue
        parts.append(f"<h2 class='intent'>{html.escape(title)} ({len(rows)} câu)</h2>")
        for q in rows:
            student = students.get(q["student_ref"])
            extra = (" · cần một lần chạy Agent" if q["requires_run"] else "") + (" · <b class='new'>MỚI</b>" if q["category"] in NEW_CATEGORIES else "")
            parts.append("<div class='q'>"
                         f"<div class='head'><span class='id'>{q['id']}</span><span>Loại: {html.escape(CATEGORY_VI.get(q['category'], q['category']))}{extra}</span></div>"
                         f"<div class='text'>{html.escape(q['question'])}</div>"
                         f"<div class='ctx'>{html.escape(who(student, q))}</div>")
            for turn in q["history"]:
                parts.append(f"<div class='ctx'>Câu hỏi trước đó trong hội thoại: \u201c{html.escape(turn['question'])}\u201d</div>")
            parts.append("<div class='label'>Đáp án vàng:</div>" + bullets(describe_gold(builder, q)))
            for note in filter(None, (n.strip() for n in q["notes"].split("\n"))):
                flagged = note.startswith("CẦN CỐ VẤN QUYẾT ĐỊNH")
                parts.append(f"<div class='{'flag' if flagged else 'note'}'>{'' if flagged else 'Ghi chú: '}{html.escape(note)}</div>")
            parts.append("<div class='check'><span><span class='box'></span>Câu hỏi hợp lý</span>"
                         "<span><span class='box'></span>Đáp án đúng</span><span><span class='box'></span>Sai</span></div>"
                         "<div class='comment'>Nhận xét:</div></div>")

    aliases = json.loads(ALIASES_PATH.read_text(encoding="utf-8")) if ALIASES_PATH.exists() else {"aliases": []}
    names = {}
    for code, row in builder.ref.courses.items():
        names.setdefault(re.sub(r"\s*\([^)]*\)", "", row["name"]).strip().lower(), []).append(code)
    parts.append("<h2 class='intent'>Phụ lục: danh sách tên gọi tắt cần duyệt</h2>"
                 f"<p>File <code>knowledge/aliases/course_aliases.json</code> ({html.escape(aliases.get('version', ''))}). "
                 "Chatbot chỉ hiểu các tên gọi tắt trong danh sách này, cộng với viết tắt chữ cái đầu tự sinh từ tên trong ontology "
                 "(ví dụ CSDL, MMT). Thầy/cô đánh dấu tên gọi tắt nào <b>không</b> dùng được.</p>"
                 "<table><tr><th>Tên gọi tắt</th><th>Học phần</th><th>Mã trong ontology</th><th>Dùng được?</th></tr>")
    for entry in aliases["aliases"]:
        key = re.sub(r"\s*\([^)]*\)", "", entry["course_name"]).strip().lower()
        codes = ", ".join(sorted(names.get(key, []))) or "(không tìm thấy)"
        flag = " (chỉ khi viết HOA)" if entry.get("case_sensitive") else ""
        parts.append(f"<tr><td><b>{html.escape(entry['alias'])}</b>{flag}</td><td>{html.escape(entry['course_name'])}</td>"
                     f"<td>{codes}</td><td><span class='box'></span> Có &nbsp; <span class='box'></span> Không</td></tr>")
    parts.append("</table><p><b>Đề xuất thêm tên gọi tắt:</b></p><div class='comment'></div><div class='comment'></div><div class='comment'></div>")
    parts.append("</body></html>")
    return "".join(parts)


def find_chrome() -> str | None:
    candidates = [os.environ.get("CHROME_PATH"), "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                  "/Applications/Chromium.app/Contents/MacOS/Chromium", r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                  r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"]
    candidates += [shutil.which(n) for n in ("google-chrome", "chromium", "chromium-browser", "chrome", "msedge")]
    return next((c for c in candidates if c and Path(c).exists()), None)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--html-only", action="store_true")
    args = parser.parse_args()
    load = lambda name: [json.loads(line) for line in (OUT / name).read_text(encoding="utf-8").splitlines()]
    questions = load("questions.jsonl")
    students = {s["ref"]: s for s in load("students.jsonl")}
    manifest = json.loads((OUT / "MANIFEST.json").read_text(encoding="utf-8"))
    builder = Builder(Path(Config.ONTOLOGY_PATH))
    builder.advisor_students = [s for s in students.values() if s.get("roster") == "advisor"]     # để in họ tên/lớp trong đáp án
    REVIEW_DIR.mkdir(exist_ok=True)
    html_path, pdf_path = REVIEW_DIR / "phieu_duyet_bo_cau_hoi.html", REVIEW_DIR / "phieu_duyet_bo_cau_hoi.pdf"
    html_path.write_text(build_html(builder, questions, students, manifest), encoding="utf-8")
    chrome = None if args.html_only else find_chrome()
    if not chrome:
        print(f"HTML: {html_path}" + ("" if args.html_only else " (không tìm thấy Chrome/Edge; mở HTML và In -> Lưu PDF)"))
        return 0
    subprocess.run([chrome, "--headless=new", "--disable-gpu", "--no-pdf-header-footer", f"--print-to-pdf={pdf_path}",
                    html_path.resolve().as_uri()], check=True, capture_output=True, timeout=180)
    print(f"PDF: {pdf_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
