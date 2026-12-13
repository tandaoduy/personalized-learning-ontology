from .common import conclusion


def evaluate(plan, code, student, fact, knowledge):
    if knowledge.curriculum_courses is None:
        raise ValueError("CURRICULUM_POLICY_MISSING")
    program_id = getattr(knowledge, "program_id", None)
    if program_id:
        # Khung CTĐT (followsTrainingProgram) đã liệt kê học phần cho đúng chương trình và chuyên ngành
        # của sinh viên; nhãn ngành/chuyên ngành cũ trên học phần (vd. INS327 chỉ gắn KHMT) không áp dụng.
        passed = code in knowledge.curriculum_courses and fact.exists
    else:
        passed = (code in knowledge.curriculum_courses and fact.exists
                  and (not fact.majors or student.major_id in fact.majors)
                  and (not fact.specializations or student.specialization_id in fact.specializations))
    return conclusion(plan, code, "curriculum_membership", bool(passed),
        "Curriculum membership confirmed" if passed else "NOT_IN_CURRICULUM",
        {"curriculum_id": student.curriculum_id, "curriculum_courses": sorted(knowledge.curriculum_courses),
         "major_id": student.major_id, "specialization_id": student.specialization_id,
         "majors": list(fact.majors), "specializations": list(fact.specializations),
         "program_id": program_id,
         "program_elective_group": next((g.group_id for g in getattr(knowledge, "elective_groups", ()) if code in g.courses), None)
                                   if program_id else None,
         "snapshot_id": knowledge.snapshot_id}, fact)
