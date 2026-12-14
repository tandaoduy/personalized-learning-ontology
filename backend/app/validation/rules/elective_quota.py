from .common import conclusion


def _evaluate_program_group(plan, code, fact, student, knowledge):
    """Nhóm tự chọn của CTĐT: không chọn thêm học phần khi nhóm đã đủ tín chỉ.

    Một kế hoạch hợp lệ khi bỏ bất kỳ học phần nào của nhóm khỏi kế hoạch thì nhóm vẫn còn thiếu,
    tức: đã_tích_lũy + tổng_chọn - học phần_lớn_nhất < X (cho phép học phần cuối vượt X vì tín chỉ không chia nhỏ).
    """
    group = next((g for g in knowledge.elective_groups if code in g.courses), None)
    inputs = {"program_id": knowledge.program_id, "snapshot_id": knowledge.snapshot_id, "rules_ref": knowledge.rules_ref}
    if group is None:
        inputs["group_id"] = None  # học phần bắt buộc của CTĐT: không có hạn ngạch tự chọn
        return conclusion(plan, code, "elective_quota", True, "Required course of program: no elective quota", inputs, fact)
    credits = {c.course_code: c.credits for c in plan.courses}
    weight = (lambda c, value: 1.0) if group.unit == "courses" else (lambda c, value: value)
    selected = sorted(c for c in credits if c in group.courses)
    completed = sorted(c for c in student.completed_courses if c in group.courses)
    completed_credits = sum(weight(c, group.course_credits[c]) for c in completed)
    selected_credits = sum(weight(c, credits[c]) for c in selected)
    largest = max((weight(c, credits[c]) for c in selected), default=0)
    passed = completed_credits < group.required_credits and \
        completed_credits + selected_credits - largest < group.required_credits
    inputs.update(group_id=group.group_id, required_credits=group.required_credits, unit=group.unit, completed_courses=completed,
                  completed_credits=completed_credits, selected_courses=selected, selected_credits=selected_credits)
    return conclusion(plan, code, "elective_quota", passed,
        "Elective group credits satisfied" if passed else "ELECTIVE_GROUP_EXCEEDED: " + group.group_id, inputs, fact)


def evaluate(plan, code, fact, student, knowledge, category_facts):
    if getattr(knowledge, "program_id", None):
        return _evaluate_program_group(plan, code, fact, student, knowledge)
    category = fact.elective_category
    inputs = {"category": category, "snapshot_id": knowledge.snapshot_id, "rules_ref": knowledge.rules_ref}
    passed = True
    if category is not None:
        quota = next((q for q in knowledge.elective_quotas if q.category == category), None)
        if quota is None:
            raise ValueError("ELECTIVE_QUOTA_POLICY_MISSING")
        completed = sorted(c for c in student.completed_courses if category_facts[c].elective_category == category)
        selected = sorted({c.course_code for c in plan.courses if category_facts[c.course_code].elective_category == category})
        remaining = max(0, quota.max_courses - len(completed))
        passed = len(selected) <= remaining
        inputs.update(max_courses=quota.max_courses, completed_courses=completed,
                      selected_courses=selected, remaining_quota=remaining,
                      category_evidence_ids=sorted(f.evidence_id for f in category_facts.values()))
    return conclusion(plan, code, "elective_quota", passed,
        "Elective quota satisfied" if passed else "ELECTIVE_QUOTA_EXCEEDED: " + category,
        inputs, fact)
