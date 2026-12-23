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
                          course_grades=dict(s.get("course_grades") or {}), course_attempts=attempts,
                          gpa_accumulated=s.get("gpa") or 0.0, total_credits_accumulated=s.get("credits_accumulated") or 0)


def grade_problems(engine, student, want: dict, codes) -> list[str]:
    from backend.app.qa.course_grades import find_grades
    problems = []
    for c in find_grades(engine, student, tuple(codes), "course").courses:
        w = want[c.code]
        got = {"taken": c.taken} if not c.taken else {"taken": True, "grade": c.grade, "status": c.status,
                                                      "attempts": [[a.number, a.grade, a.status] for a in c.attempts]}
        if got != w:
            problems.append(f"điểm {c.code}: tool={got} gold={w}")
    return problems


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
    if gold.get("type") == "grades":
        for ref, courses in gold["students"].items():
            problems += [f"{ref} {p}" for p in grade_problems(engine, profile(by_ref[ref]), courses, record["entities"])]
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


def check_session_case(record, student, engine, service, version) -> list[str] | None:
    """Nhóm câu bổ sung (CTĐT, trễ tiến độ / học gấp, tên gọi thiếu, học phần ngoài CTĐT, vì sao phải học).
    Trả None nếu câu không thuộc nhóm này."""
    from backend.app.qa.program_info import course_homes, get_program_info
    from backend.app.qa.understanding import EntityLinker
    gold, problems = record["gold"], []
    kind = gold.get("type")
    if kind == "grades":
        if gold["kind"] == "course":
            return grade_problems(engine, profile(student), gold["courses"], record["entities"])
        from backend.app.qa.course_grades import find_grades
        r = find_grades(engine, profile(student), (), gold["kind"])
        got = (r.gpa, r.credits) + ((len(r.courses),) if gold["kind"] == "all" else ())
        want = (gold["gpa"], gold["credits"]) + ((gold["course_count"],) if gold["kind"] == "all" else ())
        return [] if got == want else [f"GPA/tín chỉ/số môn: tool={got} gold={want}"]
    if kind == "own_failed":
        r = find_failed_courses(engine, service, profile(student), version)
        got = sorted(c.code for c in r.owed)
        return [] if got == sorted(gold["owed"]) else [f"môn nợ: tool={got} gold={sorted(gold['owed'])}"]
    if kind == "code_only":
        return [] if gold["code"] in EntityLinker(engine.course_data, resolve_student_program(engine, profile(student)).scope).link(
            record["question"])[0].candidates + (gold["code"],) else ["mã sai"]
    if kind in ("program_courses", "program_overview", "program_list"):
        r = get_program_info(engine, service, profile(student), record["question"], version, original=record["question"])
        if kind == "program_list":
            got = sorted(x.program_id for x in r.programs)
            return [] if got == gold["programs"] else [f"programs: tool={got} gold={gold['programs']}"]
        if r.program_id != gold["program_id"]:
            return [f"program: tool={r.program_id} gold={gold['program_id']}"]
        codes = {c.code for c in r.courses}
        if kind == "program_overview":
            if len(codes) != gold["course_count"]:
                problems.append(f"số học phần: tool={len(codes)} gold={gold['course_count']}")
            for f, v in gold["meta"].items():
                if f != "programName" and str(r.meta.get(f)) != v:
                    problems.append(f"{f}: tool={r.meta.get(f)} gold={v}")
            return problems
        if codes != set(gold["courses"]):
            problems.append(f"courses: tool-only={sorted(codes - set(gold['courses']))} gold-only={sorted(set(gold['courses']) - codes)}")
        req = sum(c.credits or 0 for c in r.courses if c.kind == "required")
        if abs(req - gold["required_credits"]) > 1e-6:
            problems.append(f"tín chỉ bắt buộc: tool={req:g} gold={gold['required_credits']:g}")
        got_groups = sorted(g.required for g in r.electives.values())
        want_groups = sorted(g["required"] for g in gold["elective_groups"].values())
        if got_groups != want_groups:
            problems.append(f"yêu cầu nhóm tự chọn: tool={got_groups} gold={want_groups}")
        if "outside" in gold:
            got_out = {c.code: sorted(h.program_id for h in homes) for c, homes in r.outside}
            want_out = {o["code"]: o["programs"] for o in gold["outside"]}
            if got_out != want_out:
                problems.append(f"ngoài CTĐT: tool={got_out} gold={want_out}")
        return problems
    if kind in ("progress", "priority"):
        gap = find_graduation_gap(engine, service, profile(student), version)
        debts, overdue = sorted(d.code for d in gap.debts), sorted(o.code for o in gap.overdue)
        if debts != gold["debts"]:
            problems.append(f"môn nợ: tool={debts} gold={gold['debts']}")
        if overdue != gold["overdue"]:
            problems.append(f"môn trễ: tool={overdue} gold={gold['overdue']}")
        if sorted(c for c, v in gap.blocking.items() if v) != sorted(gold["blocking"]):
            problems.append(f"môn nợ đang chặn: tool={sorted(gap.blocking)} gold={sorted(gold['blocking'])}")
        return problems
    if gold.get("reason") == "course_partial":
        scope = resolve_student_program(engine, profile(student)).scope
        partial = [m for m in EntityLinker(engine.course_data, scope).link(record["question"]) if m.method == "partial"]
        if not partial:
            return ["không nhận ra tên gọi thiếu (phải hỏi lại)"]
        got = list(partial[0].candidates)
        if sorted(got) != gold["candidates"]:
            problems.append(f"ứng viên: tool-only={sorted(set(got) - set(gold['candidates']))} gold-only={sorted(set(gold['candidates']) - set(got))}")
        if set(got[:len(gold["in_program"])]) != set(gold["in_program"]):
            problems.append(f"môn trong CTĐT phải đứng trước: tool={got} trong CTĐT={gold['in_program']}")
        return problems
    if record["category"] == "outside_program" and record["primary_intent"] == "COURSE_INFO":
        code = record["entities"][0]
        program = resolve_student_program(engine, profile(student)).program
        if code in program["courses"]:
            problems.append(f"{code} thuộc CTĐT của sinh viên theo tool")
        homes, _ = course_homes(engine, service, code)
        if sorted(h.program_id for h in homes) != gold["homes"]:
            problems.append(f"CTĐT có môn: tool={sorted(h.program_id for h in homes)} gold={gold['homes']}")
        info = get_course_info(service, code, version, program_id=None)
        got = {"credits": info.credits, "description": info.description}
        problems += [f"{f}: tool={got[f]!r} gold={v!r}" for f, v in gold["fields"].items() if got[f] != v]
        return problems
    if record["category"] == "why_must":
        program = resolve_student_program(engine, profile(student)).program
        entry = program["courses"].get(gold["course"])
        if entry is None or entry["kind"] != gold["category"]:
            problems.append(f"loại học phần: tool={entry and entry['kind']} gold={gold['category']}")
        return problems
    if record["category"] == "shorten_with_debts":
        gap = find_graduation_gap(engine, service, profile(student), version)
        if sorted(d.code for d in gap.debts) != gold["debts"]:
            problems.append(f"môn nợ: tool={sorted(d.code for d in gap.debts)} gold={gold['debts']}")
        return None if not problems else problems
    return None


def check(record, student, engine, service, version) -> list[str]:
    gold, intent, problems = record["gold"], record["primary_intent"], []
    if record["category"] in ("rude_only", "rude_with_question"):
        from backend.app.qa import politeness
        manners = politeness.check(record["question"])
        if (manners.rude, manners.has_question) != (True, record["category"] == "rude_with_question"):
            problems.append(f"nhận diện từ khiếm nhã: tool={manners}")
        if intent == "POLITENESS":
            return problems
    session = check_session_case(record, student, engine, service, version) if student else None
    if session is not None:
        return session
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
        session = record["gold"].get("reason") == "course_partial" or record["category"] == "why_must"
        if not session and (record["category"] in ("compound",) or record["gold"].get("type") in ("refuse", "clarify")
                            or record["should_refuse"] or record["requires_run"]):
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
