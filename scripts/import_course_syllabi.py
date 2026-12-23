"""Nhập mô tả học phần và CLO từ dchp/dchp_summary.json vào ontology.

Mặc định chỉ chạy thử (không ghi gì) và sinh báo cáo dchp/import_report.md. Thêm --apply để ghi.
  python scripts/import_course_syllabi.py              # chạy thử + báo cáo
  python scripts/import_course_syllabi.py --apply      # ghi vào ontology (một lần lưu, chỉ chèn thêm khối nhỏ vào cuối file, có sao lưu)
Nội dung lấy nguyên văn từ đề cương; xem backend/app/services/syllabus_import.py.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app.config import Config  # noqa: E402
from backend.app.services.syllabus_import import PlanRow, build_plan  # noqa: E402
from backend.app.services.training_office_service import BASE, TrainingOfficeService  # noqa: E402


def ontology_state(service: TrainingOfficeService) -> dict[str, dict]:
    graph = service._graph()
    state = {}
    for course in graph.subjects(BASE.courseCode, None):
        code = str(graph.value(course, BASE.courseCode)).strip().upper()
        state[code] = {"name": str(graph.value(course, BASE.courseName) or ""), "name_en": str(graph.value(course, BASE.courseNameEn) or ""),
                       "description": str(graph.value(course, BASE.courseDescription) or ""),
                       "outcomes": [row["text"] for row in service._outcomes_of(graph, course)]}
    return state


def write_report(path: Path, plan: list[PlanRow], applied: bool) -> None:
    counts = Counter(row.action for row in plan)
    lines = ["# Báo cáo nhập đề cương học phần", "", f"- Trạng thái: {'ĐÃ GHI vào ontology' if applied else 'chạy thử, chưa ghi'}",
             "- " + ", ".join(f"{k}: {v}" for k, v in sorted(counts.items())), ""]
    for action, title in (("import", "Sẽ nhập / đã nhập"), ("conflict", "Ontology đã có nội dung khác (giữ nguyên)"),
                          ("unchanged", "Đã đúng, không đổi"), ("skip", "Bỏ qua")):
        rows = [r for r in plan if r.action == action]
        if not rows: continue
        lines += [f"## {title} ({len(rows)})", ""]
        for r in rows:
            target = f"{r.target_code}" + (" (khớp theo tên)" if r.method == "name" else "")
            lines.append(f"- **{r.source_code or '(không mã)'}** {r.source_name} → {target or '-'}; mô tả: {'có' if r.description else 'trống'}; "
                         f"CLO: {len(r.outcomes)}" + (f"; {r.reason}" if r.reason else ""))
            lines += [f"  - lưu ý: {n}" for n in r.notes]
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", default=str(ROOT / "dchp" / "dchp_summary.json"))
    parser.add_argument("--report", default=str(ROOT / "dchp" / "import_report.md"))
    parser.add_argument("--apply", action="store_true", help="ghi vào ontology")
    args = parser.parse_args()

    entries = json.loads(Path(args.source).read_text(encoding="utf-8"))
    service = TrainingOfficeService(Config.ONTOLOGY_PATH, os.path.join(Config.BASE_DIR, "data"), Config.AGENT_RUN_STORE)
    plan = build_plan(entries, ontology_state(service))
    todo = [r for r in plan if r.action == "import"]
    if args.apply and todo:
        service.ensure_course_text_schema("syllabus-import")
        state = ontology_state(service)
        rows = []
        for r in todo:                      # chỉ ghi trường đang trống (trường đã có đúng nội dung này thì thôi)
            row = {"code": r.target_code}
            if r.description is not None and not state[r.target_code]["description"]: row["description"] = r.description
            if r.outcomes and not state[r.target_code]["outcomes"]: row["outcomes"] = [{"text": text} for text in r.outcomes]
            if len(row) > 1: rows.append(row)
        service.import_course_texts("syllabus-import", rows)
    write_report(Path(args.report), plan, applied=args.apply)
    counts = Counter(r.action for r in plan)
    print(("ĐÃ GHI " if args.apply else "CHẠY THỬ ") + f"{len(todo)} học phần; " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    print("Báo cáo:", args.report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
