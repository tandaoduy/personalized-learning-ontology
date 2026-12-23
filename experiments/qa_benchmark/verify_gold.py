"""Đối chiếu đáp án vàng (reference.py, cài đặt độc lập) với các QA tool thật. Chỉ để phát hiện sai lệch, KHÔNG sửa gold cho khớp tool.

Mỗi sai lệch phải được xem lại bằng tay và kết luận: (a) bộ đọc tham chiếu thiếu một luật học vụ hợp lệ, (b) tool sai, hoặc
(c) câu hỏi thuộc vùng mà hai bên hiểu khác nhau (loại khỏi bộ). Kết quả ghi ở verify_report.md.

  python -m experiments.qa_benchmark.verify_gold
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from backend.app.config import Config
from backend.app.models.student import CourseAttempt, StudentProfile
from backend.app.qa import find_acceleration, find_graduation_gap, find_impacted_courses, find_substitutes, get_course_info
from backend.app.qa.failed_courses import find_failed_courses
from backend.app.qa.program_context import resolve_student_program
from backend.app.qa.students import StudentLinker
from backend.app.services.ontology_evidence_service import OntologyEvidenceService
from backend.app.services.recommendation_engine import RecommendationEngine
from backend.app.services.recommendation.constants import ENGLISH_LEVEL_CHAINS

from .reference import Reference

OUT = Path(__file__).resolve().parent
ENGLISH = {c for chain in ENGLISH_LEVEL_CHAINS for c in chain}
MAX_CREDITS = 27
REF: Reference | None = None


def compliance(courses, student, *, allow_ahead: bool, label: str) -> list[str]:
    """Kiểm tra ĐỘC LẬP (bằng bộ đọc tham chiếu) rằng một tập môn được đề xuất thỏa: chưa đạt, đúng kỳ mở, đúng kỳ khuyến nghị
    (trừ học vượt), đủ tiên quyết, song hành đã đạt hoặc đăng ký cùng, tổng tín chỉ <= 27. Môn có luật đặc biệt (ghi đè tiên quyết
    riêng của CTĐT, chuỗi tiếng Anh) mà bộ đọc không mô hình hóa thì bỏ qua riêng phần tiên quyết/song hành."""
    ref, problems = REF, []
    program = ref.programs[student["program_id"]]
    spec, passed, nxt = student["spec_id"], set(student["passed_courses"]), student["current_semester"] + 1
    entries = program.entries(spec)
    codes = list(courses)
    if len(codes) != len(set(codes)):
        problems.append(f"{label}: trùng môn")
    total = sum(ref.courses[c]["credits"] for c in codes)
    if total > MAX_CREDITS:
        problems.append(f"{label}: tổng {total:g} > {MAX_CREDITS} tín chỉ")
    for c in codes:
        entry = entries.get(c)
        if entry is None:
            problems.append(f"{label}: {c} không thuộc CTĐT"); continue
        if c in passed:
            problems.append(f"{label}: {c} đã đạt")
        if not allow_ahead and ref.recommended(entry) > nxt:
            problems.append(f"{label}: {c} chưa đến kỳ khuyến nghị ({ref.recommended(entry)} > {nxt})")
        retake = c in set(student.get("failed_courses") or ())
        if c not in ENGLISH and not (ref.offered_retake(program, spec, c, nxt) if retake else ref.offered(program, spec, c, nxt)):
            problems.append(f"{label}: {c} không mở ở kỳ {nxt}")
        if c in program.overrides or c in ENGLISH:
            continue
        if not ref.prerequisites_met(program, spec, c, passed):
            problems.append(f"{label}: {c} thiếu tiên quyết")
        for co in ref.courses[c]["coreqs"]:
            if co in entries and co not in passed and co not in codes:
                problems.append(f"{label}: {c} thiếu môn song hành {co}")
    return problems


def profile(s: dict) -> StudentProfile:
    attempts = [CourseAttempt(course_code=a["course_code"], course_name=a["course_name"], grade=a["grade"], status=a["status"],
                              semester_taken=0, attempt_number=a["attempt_number"], academic_year=a["academic_year"])
                for a in s.get("course_attempts") or ()]
    return StudentProfile(student_id=s["student_id"], name=s.get("name") or "benchmark", year_admitted=s["year_admitted"], major=s["major"],
                          specialization=s["specialization"] or "", current_semester=s["current_semester"], academic_class=s["academic_class"],
                          passed_courses=list(s["passed_courses"]), failed_courses=list(s.get("failed_courses") or ()),
                          course_grades=dict(s.get("course_grades") or {}), course_attempts=attempts)


def check_advisor(record, students, engine, service, version) -> list[str]:
    """Câu của cố vấn: (1) bộ nhận diện sinh viên phải ra đúng sinh viên / đúng lý do hỏi lại / từ chối, chỉ trong lớp được
    phân công; (2) môn rớt và tiến độ tốt nghiệp của từng sinh viên khớp đáp án tính từ hồ sơ tổng hợp + bộ đọc tham chiếu."""
    roster = [s for s in students.values() if s.get("roster") == "advisor"]
    scope = [profile(s) for s in roster if s["academic_class"] in record["advisor_classes"]]
    linker = StudentLinker(scope, [s["student_id"] for s in roster])
    by_ref = {s["ref"]: s for s in roster}
    gold, problems = record["gold"], []
    question = record["history"][0]["question"] if record["history"] else record["question"]
    link = linker.link(question)
    if gold.get("type") in ("refuse", "clarify") and gold["reason"] != "student_missing":
        if not link.problem or link.problem["reason"] != gold["reason"]:
            problems.append(f"linker: problem={link.problem} gold={gold['reason']}")
        elif gold["reason"] == "student_ambiguous":
            got = {c["student_id"] for c in link.problem["candidates"]}
            want = {by_ref[r]["student_id"] for r in gold["candidates"]}
            if got != want:
                problems.append(f"ambiguous candidates: tool={sorted(got)} gold={sorted(want)}")
        return problems
    if gold.get("type") == "clarify":                     # student_missing: không nêu ai, không được tự gán sinh viên
        if link.students or link.problem:
            problems.append(f"linker gán sinh viên dù câu không nêu: {[s.student_id for s in link.students]} {link.problem}")
        return problems
    want = [by_ref[r]["student_id"] for r in record["student_refs"]]
    got = [s.student_id for s in link.students]
    if link.problem or sorted(got) != sorted(want):
        problems.append(f"linker: tool={got} problem={link.problem} gold={want}")
    if gold.get("type") == "failed":
        for ref, f in gold["students"].items():
            r = find_failed_courses(engine, service, profile(by_ref[ref]), version)
            if [c.code for c in r.owed] != f["owed"] or [c.code for c in r.recovered] != f["recovered"]:
                problems.append(f"{ref}: owed tool={[c.code for c in r.owed]} gold={f['owed']}; "
                                f"recovered tool={[c.code for c in r.recovered]} gold={f['recovered']}")
            for c in r.owed:
                if f["blocks"].get(c.code) is not None and set(c.blocks) != set(f["blocks"][c.code]):
                    problems.append(f"{ref} {c.code} chặn: tool={sorted(c.blocks)} gold={f['blocks'][c.code]}")
    if "missing_required" in gold:
        ref = record["student_refs"][0]
        got_gap = set(find_graduation_gap(engine, service, profile(by_ref[ref]), version).missing_required_codes)
        if got_gap != set(gold["missing_required"]):
            problems.append(f"gap: tool-only={sorted(got_gap - set(gold['missing_required']))} gold-only={sorted(set(gold['missing_required']) - got_gap)}")
    return problems


def check(record, student, engine, service, version) -> list[str]:
    gold, intent, problems = record["gold"], record["primary_intent"], []
    if record["category"] in ("compound",) or gold.get("type") in ("refuse", "clarify") or record["should_refuse"] or record["requires_run"]:
        return problems
    if intent == "COURSE_INFO":
        code = record["entities"][0]
        program_id = resolve_student_program(engine, profile(student)).program_id if student else None
        info = get_course_info(service, code, version, program_id=program_id)
        got = {"name": info.name, "credits": info.credits, "prerequisites": sorted(info.prerequisites), "corequisites": sorted(info.corequisites),
               "description": info.description, "outcomes": [o.text for o in info.outcomes]}
        for field, want in gold["fields"].items():
            if field == "prerequisites" or field == "corequisites":
                want = sorted(want)
            if got[field] != want:
                problems.append(f"{field}: tool={got[field]!r} gold={want!r}")
        return problems
    st = profile(student)
    if intent == "IMPACT":
        result = find_impacted_courses(engine, service, st, gold["failed_course"], version)
        if set(result.all_codes) != set(gold["all"]):
            problems.append(f"impact: tool-only={sorted(set(result.all_codes) - set(gold['all']))} gold-only={sorted(set(gold['all']) - set(result.all_codes))}")
    elif intent == "GRAD_GAP":
        result = find_graduation_gap(engine, service, st, version)
        got = set(result.missing_required_codes)
        if got != set(gold["missing_required"]):
            problems.append(f"gap: tool-only={sorted(got - set(gold['missing_required']))} gold-only={sorted(set(gold['missing_required']) - got)}")
    elif intent == "SUBSTITUTE":
        result = find_substitutes(engine, service, st, gold["course"], version)
        if result.status not in gold.get("acceptable_statuses", [gold["status"]]):
            problems.append(f"status: tool={result.status} gold={gold['status']}")
        elif gold["status"] == "substitutable":
            extra = {c.code for c in result.candidates} - set(gold["pool"])
            if extra:
                problems.append(f"candidates outside gold pool: {sorted(extra)}")
            ahead = {c.code for c in result.candidates} & set(gold["ahead_excluded"])
            if ahead:
                problems.append(f"candidate chưa đến kỳ khuyến nghị: {sorted(ahead)}")
            for cand in result.candidates:
                if cand.plan_credits_after > MAX_CREDITS:
                    problems.append(f"{cand.code}: kế hoạch sau khi thay {cand.plan_credits_after:g} > {MAX_CREDITS} tín chỉ")
                problems += compliance([cand.code], student, allow_ahead=False, label=f"ứng viên {cand.code}")
            if result.status == "no_alternatives":     # "không có môn thay" chỉ đúng nếu mọi môn trong pool bị tool loại kèm luật cụ thể
                unexplained = set(gold["pool"]) - {r.code for r in result.rejected if r.rules}
                if unexplained:
                    problems.append(f"no_alternatives but pool members not rejected by a rule: {sorted(unexplained)}")
    elif intent == "ACCELERATE":
        result = find_acceleration(engine, service, st, version, gold.get("target_credits"))
        codes = {c.code for c in result.candidates}
        problems += compliance(result.baseline_courses, student, allow_ahead=False, label="kế hoạch đúng tiến độ")
        problems += compliance(result.accelerated_courses, student, allow_ahead=True, label="kế hoạch học vượt")
        if result.accelerated_credits > MAX_CREDITS or result.baseline_credits > MAX_CREDITS:
            problems.append("kế hoạch vượt 27 tín chỉ")
        if codes - set(gold["pool_upper_bound"]):
            problems.append(f"candidates outside pool: {sorted(codes - set(gold['pool_upper_bound']))}")
        if codes & set(gold["due_now_or_earlier"]):
            problems.append(f"candidates already due: {sorted(codes & set(gold['due_now_or_earlier']))}")
    return problems


def exhaustive_audit(engine, service, version, students, limit_per_student: int | None = None) -> list[str]:
    """Không chỉ các câu đã sinh: thử MỌI học phần tự chọn của MỌI sinh viên tổng hợp (SUBSTITUTE) và nhiều mức tín chỉ (ACCELERATE),
    xác nhận mọi đề xuất đều thỏa ràng buộc cứng. Trả về danh sách vi phạm (rỗng = đạt)."""
    global REF
    REF = REF or Reference(Config.ONTOLOGY_PATH)
    problems = []
    for student in students:
        st, program = profile(student), REF.programs[student["program_id"]]
        entries = program.entries(student["spec_id"])
        electives = sorted(c for c, e in entries.items() if e["kind"] == "elective" and e["group"] and c not in set(student["passed_courses"]))
        for code in electives[:limit_per_student]:
            try:
                result = find_substitutes(engine, service, st, code, version)
            except Exception as exc:                     # noqa: BLE001
                problems.append(f"{student['ref']} SUBSTITUTE {code}: {type(exc).__name__}: {exc}")
                continue
            for cand in result.candidates:
                if cand.plan_credits_after > MAX_CREDITS:
                    problems.append(f"{student['ref']} SUBSTITUTE {code}->{cand.code}: {cand.plan_credits_after:g} tc")
                problems += [f"{student['ref']} SUBSTITUTE {code}: {p}" for p in compliance([cand.code], student, allow_ahead=False, label=f"ứng viên {cand.code}")]
        for target in (None, 15, 20, 24, 27):
            try:
                result = find_acceleration(engine, service, st, version, target)
            except Exception as exc:                     # noqa: BLE001
                problems.append(f"{student['ref']} ACCELERATE target={target}: {type(exc).__name__}: {exc}")
                continue
            problems += [f"{student['ref']} ACCELERATE target={target}: {p}" for p in
                         compliance(result.baseline_courses, student, allow_ahead=False, label="đúng tiến độ")
                         + compliance(result.accelerated_courses, student, allow_ahead=True, label="học vượt")]
            if target is not None and result.accelerated_credits > min(float(target), MAX_CREDITS):
                problems.append(f"{student['ref']} ACCELERATE target={target}: {result.accelerated_credits:g} tc vượt mức yêu cầu")
    return problems


def main() -> int:
    records = [json.loads(l) for l in (OUT / "questions.jsonl").read_text(encoding="utf-8").splitlines()]
    students = {s["ref"]: s for s in (json.loads(l) for l in (OUT / "students.jsonl").read_text(encoding="utf-8").splitlines())}
    global REF
    REF = Reference(Config.ONTOLOGY_PATH)
    engine = RecommendationEngine(Config.ONTOLOGY_PATH)
    service = OntologyEvidenceService(Config.ONTOLOGY_PATH, graph=engine.graph)
    version = service.ontology_version
    checked = bad = advisor_checked = 0
    lines = ["# Đối chiếu đáp án vàng với tool", ""]
    for record in records:
        if record.get("role") == "advisor":
            try:
                problems = check_advisor(record, students, engine, service, version)
            except Exception as exc:                  # noqa: BLE001
                problems = [f"tool error: {type(exc).__name__}: {exc}"]
            advisor_checked += 1
            if problems:
                bad += 1
                lines.append(f"- **{record['id']}** ({record['category']}, cố vấn): {record['question']}")
                lines += [f"  - {p}" for p in problems]
            continue
        student = students.get(record["student_ref"])
        try:
            problems = check(record, student, engine, service, version)
        except Exception as exc:                      # noqa: BLE001 - mọi lỗi tool đều phải được ghi nhận, không nuốt
            problems = [f"tool error: {type(exc).__name__}: {exc}"]
        if record["category"] in ("compound",) or record["gold"].get("type") in ("refuse", "clarify") or record["should_refuse"] or record["requires_run"]:
            continue
        checked += 1
        if problems:
            bad += 1
            lines.append(f"- **{record['id']}** ({record['category']}, {record['program_id']}): {record['question']}")
            lines += [f"  - {p}" for p in problems]
    audit = exhaustive_audit(engine, service, version, list(students.values())) if "--exhaustive" in sys.argv else None
    if audit is not None:
        bad += len(audit)
        lines += ["", f"## Kiểm tra vét cạn ràng buộc cứng: {len(audit)} vi phạm"] + [f"- {p}" for p in audit[:200]]
    lines.insert(2, f"Đã đối chiếu {checked} câu có đáp án máy tính được và {advisor_checked} câu của cố vấn "
                    f"(nhận diện sinh viên + môn rớt / tiến độ tốt nghiệp); lệch: **{bad}**.\n")
    (OUT / "verify_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"checked={checked} advisor_checked={advisor_checked} mismatches={bad}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
