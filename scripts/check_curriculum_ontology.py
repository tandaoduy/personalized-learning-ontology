"""Kiểm tra khung CTĐT trong ontology bằng SPARQL (knowledge/queries/curriculum).

Ví dụ:
    python scripts/check_curriculum_ontology.py                       # danh sách CTĐT + toàn bộ kiểm tra
    python scripts/check_curriculum_ontology.py --program CNTT_CLC_2026   # thêm khối kiến thức, học phần, học kỳ
    python scripts/check_curriculum_ontology.py --json                # xuất JSON

Mã thoát: 0 nếu không có vi phạm mức error, 1 nếu có. Script chỉ đọc ontology.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from backend.app.config import Config  # noqa: E402
from backend.app.services.curriculum_sparql import run_checks, run_view  # noqa: E402
from backend.app.services.graph_cache import load_graph  # noqa: E402


def table(rows: list[dict], limit: int = 50) -> str:
    if not rows:
        return "  (không có dòng nào)"
    cols = list(rows[0])
    shown = rows[:limit]
    width = {c: min(40, max(len(c), *(len(str(r.get(c, ""))) for r in shown))) for c in cols}
    line = lambda values: "  " + " | ".join(str(v if v is not None else "")[:40].ljust(width[c]) for c, v in zip(cols, values))
    out = [line(cols), "  " + "-+-".join("-" * width[c] for c in cols)]
    out += [line([r.get(c) for c in cols]) for r in shown]
    if len(rows) > limit:
        out.append(f"  … còn {len(rows) - limit} dòng")
    return "\n".join(out)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--ontology", default=Config.ONTOLOGY_PATH, help="Đường dẫn file RDF (mặc định: Config.ONTOLOGY_PATH)")
    parser.add_argument("--program", help="Mã CTĐT cần xem chi tiết (programCode hoặc TrainingProgram_<mã>)")
    parser.add_argument("--json", action="store_true", help="Xuất kết quả dạng JSON")
    args = parser.parse_args()

    graph = load_graph(Path(args.ontology))
    report = {"programs": run_view(graph, "programs")}
    if args.program:
        try:
            report["program"] = {view: run_view(graph, view, args.program) for view in ("info", "sections", "courses", "semesters", "relations")}
        except ValueError as exc:
            codes = ", ".join(str(p.get("code") or p["program"]) for p in report["programs"])
            print(f"Không tìm thấy CTĐT {args.program} ({exc}). Các CTĐT hiện có: {codes}", file=sys.stderr)
            return 2
    report["checks"] = run_checks(graph)
    errors = sum(len(c["rows"]) for c in report["checks"] if c["severity"] == "error")

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
        return 1 if errors else 0

    print("== Danh sách CTĐT ==")
    print(table(report["programs"]))
    for view, rows in report.get("program", {}).items():
        print(f"\n== {args.program}: {view} ==")
        print(table(rows))
    print("\n== Kiểm tra tính nhất quán ==")
    for check in report["checks"]:
        status = "OK " if not check["rows"] else ("LỖI" if check["severity"] == "error" else "CẢNH BÁO")
        print(f"[{status}] {check['check_id']} {check['description']} ({len(check['rows'])} dòng)")
        if check["rows"]:
            print(table(check["rows"], limit=20))
    print(f"\nTổng vi phạm mức error: {errors}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
