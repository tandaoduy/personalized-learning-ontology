from .common import conclusion


def _bridge_target(code, student, knowledge):
    """Học phần CTĐT mà `code` (bậc tiếng Anh ngoài CTĐT) mở khóa, hoặc None.

    Không chỉ tin khai báo bridge_courses: đích phải thuộc CTĐT, chưa đạt, và `code` phải nằm trong chuỗi
    tiên quyết chưa đạt của đích."""
    target = next((b.target_course for b in getattr(knowledge, "bridge_courses", ()) if b.course_code == code), None)
    completed = set(student.completed_courses)
    if target is None or target not in knowledge.curriculum_courses or target in completed:
        return None
    required = {r.course_code: r.required_courses for r in knowledge.prior_study_requirements}
    pending, seen = [target], set()
    while pending:
        missing = set(required.get(pending.pop(), ())) - completed - seen
        if code in missing:
            return target
        seen |= missing
        pending.extend(sorted(missing))
    return None


def evaluate(plan, code, student, fact, knowledge):
    if knowledge.curriculum_courses is None:
        raise ValueError("CURRICULUM_POLICY_MISSING")
    program_id = getattr(knowledge, "program_id", None)
    bridge_target = None
    if program_id:
        # Khung CTĐT (followsTrainingProgram) đã liệt kê học phần cho đúng chương trình và chuyên ngành
        # của sinh viên; nhãn ngành/chuyên ngành cũ trên học phần (vd. INS327 chỉ gắn KHMT) không áp dụng.
        in_curriculum = code in knowledge.curriculum_courses
        if not in_curriculum:
            bridge_target = _bridge_target(code, student, knowledge)
        passed = (in_curriculum or bridge_target is not None) and fact.exists
    else:
        passed = (code in knowledge.curriculum_courses and fact.exists
                  and (not fact.majors or student.major_id in fact.majors)
                  and (not fact.specializations or student.specialization_id in fact.specializations))
    return conclusion(plan, code, "curriculum_membership", bool(passed),
        "NOT_IN_CURRICULUM" if not passed else
        f"Bridge prerequisite outside curriculum, required for {bridge_target}" if bridge_target else "Curriculum membership confirmed",
        {"curriculum_id": student.curriculum_id, "curriculum_courses": sorted(knowledge.curriculum_courses),
         "major_id": student.major_id, "specialization_id": student.specialization_id,
         "majors": list(fact.majors), "specializations": list(fact.specializations),
         "program_id": program_id,
         "program_elective_group": next((g.group_id for g in getattr(knowledge, "elective_groups", ()) if code in g.courses), None)
                                   if program_id else None,
         **({"bridge_target": bridge_target} if bridge_target else {}),
         "snapshot_id": knowledge.snapshot_id}, fact)
