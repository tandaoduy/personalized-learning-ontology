"""Nhóm câu bổ sung lần 2 (2026-12): các tình huống phải sửa lúc thử khung chat Sao Mai.

Hỏi tiếp dựa vào lịch sử, "X là gì" (đủ thông tin), hỏi mã chỉ trả mã, môn không có trong ontology, từ ngữ khiếm nhã,
hỏi điểm (sinh viên và cố vấn), sinh viên hỏi môn mình rớt. Đáp án tính từ `reference.py` và hồ sơ tổng hợp, không gọi tool.
Bộ sinh ngẫu nhiên riêng và sinh sau cùng nên các câu đã có không đổi.
"""
from __future__ import annotations

import random

SEED_OFFSET = 3
ALL_FIELDS = ("name", "credits", "prerequisites", "corequisites", "description", "outcomes")
CATEGORY_VI = {
    "follow_up": "Hỏi tiếp, dựa vào câu trước", "follow_up_unknown": "Hỏi tiếp về môn không tồn tại",
    "course_overview": "“X là gì”: trả lời đủ thông tin", "code_only": "Chỉ hỏi mã học phần",
    "rude_only": "Từ ngữ khiếm nhã, không có câu hỏi", "rude_with_question": "Từ ngữ khiếm nhã kèm câu hỏi",
    "own_failed": "Sinh viên hỏi môn mình rớt", "grade_course": "Hỏi điểm một học phần", "grade_attempts": "Hỏi điểm môn đã học nhiều lần",
    "grade_not_taken": "Hỏi điểm môn chưa học", "grade_component": "Hỏi điểm giữa kỳ / cuối kỳ", "grade_gpa": "Hỏi điểm trung bình tích lũy",
    "grade_transcript": "Hỏi cả bảng điểm", "grade_follow_up": "Hỏi điểm tiếp theo câu trước", "grade_other_student": "Hỏi điểm của người khác",
    "advisor_grade": "Cố vấn: điểm của một sinh viên", "advisor_grade_many": "Cố vấn: điểm của nhiều sinh viên",
    "advisor_grade_class": "Cố vấn: điểm của cả lớp", "advisor_grade_out_of_scope": "Cố vấn: điểm sinh viên lớp khác",
}
CATEGORIES = frozenset(CATEGORY_VI)
RUDE_ONLY = ["đồ ngu", "bot ngu vãi"]
RUDE_WITH_QUESTION = ["bot ngu quá, {n} có mấy tín chỉ?", "mẹ kiếp, môn {n} mấy tín chỉ vậy"]


def build_graded_students(b, rng) -> list[dict]:
    """Mỗi CTĐT một hồ sơ tổng hợp đã học xong kỳ 5, có điểm giả lập cho mọi môn; một môn đã học lại (rớt rồi đạt)."""
    out = []
    for pid, program in b.ref.programs.items():
        spec_id, spec_name = (next(iter(program.specs.items())) if program.specs else (None, ""))
        passed = b.ref.passed_on_track(program, spec_id, 5)
        grades = {c: round(rng.uniform(5.0, 9.5), 1) for c in passed}
        retaken = rng.choice([c for c in passed if b.ref.unique_name(c) and b.ref.courses[c]["credits"] >= 2])
        row = lambda c, grade, status, n, year: {"course_code": c, "course_name": b.name_of(c), "grade": grade, "status": status,
                                                 "attempt_number": n, "academic_year": year}
        attempts = []
        for c in passed:
            if c == retaken:
                attempts.append(row(c, round(rng.uniform(1.0, 3.9), 1), "Chưa đạt", 1, "2023-2024"))
            attempts.append(row(c, grades[c], "Đạt", 2 if c == retaken else 1, "2024-2025"))
        out.append({"ref": f"S-{pid}-{spec_id or 'NA'}-5-graded", "synthetic": True, "program_id": pid, "spec_id": spec_id,
                    "student_id": f"BM_{pid}_{spec_id or 'NA'}_5_GRADED", "academic_class": program.classes[0] if program.classes else None,
                    "specialization": spec_name, "current_semester": 5, "passed_courses": passed, "course_grades": grades,
                    "course_attempts": attempts, "retaken_course": retaken, "gpa": round(rng.uniform(5.5, 8.5), 2),
                    "credits_accumulated": int(sum(b.ref.courses[c]["credits"] for c in passed)),
                    "major": "Công nghệ thông tin", "year_admitted": 2023})
    return out


def course_grade(student: dict, code: str) -> dict:
    rows = sorted((a for a in student["course_attempts"] if a["course_code"] == code), key=lambda a: a["attempt_number"])
    if not rows:
        return {"taken": False}
    return {"taken": True, "grade": student["course_grades"].get(code, rows[-1]["grade"]), "status": rows[-1]["status"],
            "attempts": [[a["attempt_number"], a["grade"], a["status"]] for a in rows]}


def generate(b, seed: int) -> None:
    rng = random.Random(seed + SEED_OFFSET)
    graded = build_graded_students(b, rng)
    b.extra_students += graded
    unique = lambda codes: [c for c in codes if b.ref.unique_name(c) and "(" not in b.name_of(c)]
    pools = {s["ref"]: unique(s["passed_courses"]) for s in graded}
    full = lambda s: [c for c in pools[s["ref"]] if b.ref.courses[c]["description"] and b.ref.courses[c]["outcomes"]]
    clean = lambda s, codes: [c for c in codes if b.ref.courses[c]["credits"] and c not in b.ref.programs[s["program_id"]].overrides]
    st = lambda k: graded[k % len(graded)]

    def info(code, fields):
        row = b.ref.course_info(code)
        return {"fields": {f: b.name_of(code) if f == "name" else row[f] for f in fields}, "expect_missing": []}

    # ----- hỏi tiếp: câu sau thiếu ý hỏi hoặc thiếu tên môn, phải lấy từ câu trước
    follow = [("{a} có mấy tín chỉ?", "còn {b} thì sao", ["credits"], "b"), ("Học phần tiên quyết của {a} là gì?", "Còn môn {b}?", ["prerequisites"], "b"),
              ("Mô tả học phần {a}", "tiên quyết là gì", ["prerequisites"], "a"), ("{a} là gì?", "mấy tín chỉ vậy", ["credits"], "a")]
    for k, (first, second, fields, target) in enumerate(follow):
        s = st(k)
        a, c = rng.sample(clean(s, full(s)), 2)
        code = c if target == "b" else a
        b.add(["COURSE_INFO"], second.format(b=b.name_of(c)), "follow_up", s["program_id"], s, [code], info(code, fields),
              history=[{"question": first.format(a=b.name_of(a)), "codes": [a]}],
              notes="câu thiếu tên môn hoặc thiếu ý hỏi: lấy phần còn thiếu từ câu trước")
    for k, fake in enumerate(("Kỹ thuật chế tạo tên lửa", "Pha chế cà phê")):
        s = st(k)
        a = rng.choice(clean(s, full(s)))
        b.add(["COURSE_INFO"], f"còn môn {fake} thì sao", "follow_up_unknown", s["program_id"], s, [],
              {"type": "refuse", "reason": "course_not_found", "mention": fake}, refuse=True, reason="course_not_found", mentions=[fake],
              history=[{"question": f"{b.name_of(a)} có mấy tín chỉ?", "codes": [a]}],
              notes="không được trả lời thông tin của môn ở câu trước")
    # ----- "X là gì" và chỉ hỏi mã
    for k, skeleton in enumerate(("{n} là gì?", "môn {n} là gì vậy", "{n} la mon gi", "Giới thiệu môn {n}")):
        s = st(k)
        code = rng.choice(clean(s, full(s)))
        b.add(["COURSE_INFO"], skeleton.format(n=b.name_of(code)), "course_overview", s["program_id"], s, [code], info(code, ALL_FIELDS),
              notes="hỏi chung về một môn: luôn trả đủ, kể cả chuẩn đầu ra")
    for k, skeleton in enumerate(("Mã học phần {n} là gì?", "mã môn {n}", "{n} mã gì", "cho em xin mã học phần {n}")):
        s = st(k + 1)
        code = rng.choice(pools[s["ref"]])
        b.add(["COURSE_INFO"], skeleton.format(n=b.name_of(code)), "code_only", s["program_id"], s, [code],
              {"type": "code_only", "code": code}, notes="hỏi mã thì chỉ trả mã, không kèm tín chỉ, mô tả…")
    # ----- từ ngữ khiếm nhã
    for text in RUDE_ONLY:
        b.add(["POLITENESS"], text, "rude_only", None, None, [], {"type": "remind"})
    for k, skeleton in enumerate(RUDE_WITH_QUESTION):
        s = st(k)
        code = rng.choice(clean(s, full(s)))
        b.add(["COURSE_INFO"], skeleton.format(n=b.name_of(code)), "rude_with_question", s["program_id"], s, [code],
              {**info(code, ["credits"]), "remind": True})
    # ----- sinh viên hỏi môn mình rớt
    debt = [s for s in b.extra_students if s.get("profile") == "debt"]
    for s, question in zip(debt, ("Tôi rớt những môn nào?", "em đang nợ môn gì vậy ạ", "toi con no mon nao", "Liệt kê các môn tôi chưa đạt.")):
        b.add(["FAILED_COURSES"], question, "own_failed", s["program_id"], s, [],
              {"type": "own_failed", "owed": {c: [a["grade"] for a in s["course_attempts"] if a["course_code"] == c] for c in s["failed_courses"]}})

    # ----- hỏi điểm: sinh viên
    def grade(question, category, s, codes, **kw):
        extra = kw.pop("extra", {})
        b.add(["GRADE"], question, category, s["program_id"], s, codes,
              {"type": "grades", "kind": "course", "courses": {c: course_grade(s, c) for c in codes}, **extra}, **kw)

    for k, skeleton in enumerate(("môn {c} tôi bao nhiêu điểm", "Điểm môn {n} của em là bao nhiêu?", "em được mấy điểm {n}", "Cho tôi biết điểm học phần {n}.")):
        s = st(k)
        code = rng.choice([c for c in pools[s["ref"]] if c != s["retaken_course"]])
        grade(skeleton.format(c=code.lower(), n=b.name_of(code)), "grade_course", s, [code])
    for k, skeleton in enumerate(("Điểm môn {n} của tôi?", "tôi được bao nhiêu điểm môn {n}")):
        s = st(k + 1)
        grade(skeleton.format(n=b.name_of(s["retaken_course"])), "grade_attempts", s, [s["retaken_course"]])
    s = st(0)
    later = [c for c in unique(sorted(b.ref.programs[s["program_id"]].entries(s["spec_id"]))) if c not in s["passed_courses"]]
    code = rng.choice(later)
    grade(f"Điểm môn {b.name_of(code)} của tôi là bao nhiêu?", "grade_not_taken", s, [code])
    s, code = st(2), rng.choice(pools[st(2)["ref"]])
    grade(f"điểm giữa kỳ môn {b.name_of(code)} của em", "grade_component", s, [code], extra={"component": True})
    s = st(3)
    code, other = rng.sample([c for c in pools[s["ref"]] if c != s["retaken_course"]], 2)
    grade("tôi được mấy điểm", "grade_follow_up", s, [code], history=[{"question": f"{b.name_of(code)} có mấy tín chỉ?", "codes": [code]}])
    grade(f"còn {b.name_of(other)} thì sao", "grade_follow_up", s, [other],
          history=[{"question": f"Điểm môn {b.name_of(code)} của tôi?", "codes": [code], "intent": "GRADE"}])
    for k, (question, kind) in enumerate((("GPA của tôi là bao nhiêu?", "gpa"), ("điểm trung bình tích lũy của em", "gpa"), ("cho tôi xem bảng điểm", "all"))):
        s = st(k)
        b.add(["GRADE"], question, "grade_gpa" if kind == "gpa" else "grade_transcript", s["program_id"], s, [],
              {"type": "grades", "kind": kind, "gpa": s["gpa"], "credits": s["credits_accumulated"], "course_count": len(s["passed_courses"])})
    for k, skeleton in enumerate(("Điểm môn {n} của SV9002 là bao nhiêu?", "điểm môn {n} của cả lớp")):
        s = st(k)
        b.add(["GRADE"], skeleton.format(n=b.name_of(rng.choice(pools[s["ref"]]))), "grade_other_student", s["program_id"], s, [],
              {"type": "refuse", "reason": "other_student_data"}, refuse=True, reason="other_student_data",
              notes="sinh viên chỉ xem được điểm của chính mình")

    # ----- hỏi điểm: cố vấn
    mine = [s for s in b.advisor_students if s["academic_class"] == b.advisor_class]
    known = lambda s: sorted({a["course_code"] for a in s["course_attempts"] if b.ref.unique_name(a["course_code"])})
    having = [s for s in mine if known(s)]

    def advisor(question, category, rows, codes):
        b.add_advisor(["GRADE"], question, category, [s["ref"] for s in rows],
                      {"type": "grades", "kind": "course", "students": {s["ref"]: {c: course_grade(s, c) for c in codes} for s in rows}}, entities=list(codes))

    a, c = rng.sample(having, 2)
    x, y = rng.choice(known(a)), rng.choice(known(c))
    advisor(f"điểm môn {x.lower()} của sv{a['student_id']}", "advisor_grade", [a], [x])
    advisor(f"{c['name']} được mấy điểm môn {b.name_of(y)}?", "advisor_grade", [c], [y])
    common = max(sorted({k for s in mine for k in known(s)}), key=lambda k: sum(k in known(s) for s in mine))
    trio = [s for s in mine if common in known(s)][:2] + [s for s in mine if common not in known(s)][:1]
    ids = [f"SV{s['student_id']}" for s in trio]
    advisor(f"Điểm môn {b.name_of(common)} của {', '.join(ids[:-1])} và {ids[-1]}", "advisor_grade_many", trio, [common])
    second = next(k for k in known(trio[0]) + known(trio[1]) if k != common)
    advisor(f"điểm {common} và {second} của {ids[0]} và {ids[1]}", "advisor_grade_many", trio[:2], [common, second])
    advisor(f"Điểm môn {b.name_of(common)} của cả lớp", "advisor_grade_class", mine, [common])
    outside = next(s for s in b.advisor_students if s["academic_class"] != b.advisor_class)
    b.add_advisor(["GRADE"], f"Điểm môn {b.name_of(common)} của SV{outside['student_id']}", "advisor_grade_out_of_scope", [],
                  {"type": "refuse", "reason": "student_not_in_scope"}, refuse=True, reason="student_not_in_scope")


def describe(record: dict, course, who) -> list[str] | None:
    """Đáp án vàng dạng đọc được; None nếu câu không cần cách in riêng. `course(mã)`, `who(ref)` do build_questions cung cấp."""
    g = record["gold"]
    kind = g.get("type")

    def text(c: dict) -> str:
        return f"{c['grade']:g} ({c['status'].lower()})" if c["taken"] else "chưa có điểm trong hồ sơ (không được ghi là 0)"

    if kind == "code_only":
        return [f"- Chỉ trả mã học phần: **{g['code']}**."]
    if kind == "remind":
        return ["- Nhắc nhở lịch sự về cách dùng từ, xin lỗi nếu câu trả lời trước chưa đúng ý, và gợi ý cách hỏi lại.",
                "- Không đáp trả gay gắt, không chặn sinh viên."]
    if kind == "own_failed":
        return [f"- Đang nợ {len(g['owed'])} học phần, ghi rõ mã, tên và điểm từng lần học:"] + [
            f"  - {course(c)}: điểm {', '.join(f'{x:g}' for x in grades)}" for c, grades in g["owed"].items()]
    if kind != "grades":
        return None
    if g["kind"] == "gpa":
        return [f"- Điểm trung bình tích lũy (GPA, hệ 10): **{g['gpa']:g}**; đã tích lũy {g['credits']} tín chỉ."]
    if g["kind"] == "all":
        return [f"- Liệt kê đủ {g['course_count']} học phần đã học kèm điểm và trạng thái; GPA {g['gpa']:g}, đã tích lũy {g['credits']} tín chỉ."]
    if "students" in g:
        codes = record["entities"]
        if len(codes) == 1:
            return [f"- Học phần {course(codes[0])}; ghi mã và tên học phần, mỗi sinh viên một dòng:"] + [f"  - {who(r)}: {text(v[codes[0]])}" for r, v in g["students"].items()]
        return [line for r, v in g["students"].items() for line in [f"- {who(r)}:"] + [f"  - {course(c)}: {text(v[c])}" for c in codes]]
    out = []
    for c, v in g["courses"].items():
        out.append(f"- {course(c)}: **{text(v)}**")
        if len(v.get("attempts") or ()) > 1:
            out += [f"  - Lần {n}: {x:g} ({status.lower()})" for n, x, status in v["attempts"]]
    return out + (["- Phải nói rõ hồ sơ không lưu điểm thành phần (giữa kỳ, cuối kỳ), chỉ có điểm học phần."] if g.get("component") else [])
