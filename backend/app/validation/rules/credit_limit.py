from .common import conclusion

# Remaining-pool exemption (decided by the project owner, 2026-12-09):
# when every course the student is eligible for next term adds up to less than
# the per-term minimum, a plan that registers *all* of those courses satisfies
# the minimum.  Any plan that leaves an eligible course out is still rejected.
MIN_CREDIT_EXEMPTION_ID = "remaining-pool-min-exemption-v1"


# Extension (2026-12-11): eligible courses that the elective quota would reject if added to the plan
# (e.g. three alternatives for the last general-elective slot) are not counted as "left out".
def evaluate(plan, code, min_credits: float = 0.0, max_credits: float = 27.0,
             available_course_codes=None, quota_blocked_codes=()):
    total = plan.total_credits
    plan_codes = {course.course_code for course in plan.courses}
    blocked = frozenset(quota_blocked_codes or ()) - plan_codes
    pool = frozenset(available_course_codes or ()) - blocked
    exempt = bool(pool) and 0 < total < min_credits and pool <= plan_codes
    effective_min = total if exempt else min_credits
    passed = effective_min <= total <= max_credits
    if total > max_credits:
        message = "CREDIT_LIMIT_EXCEEDED"
    elif total < effective_min:
        message = "CREDIT_BELOW_MINIMUM"
    elif exempt:
        message = "Credit minimum exempted: plan registers every remaining eligible course"
    else:
        message = "Credit limit satisfied"
    inputs = {"total_credits": total, "min_credits": min_credits, "max_credits": max_credits}
    if exempt:
        inputs.update({
            "effective_min_credits": effective_min,
            "min_credit_exemption": MIN_CREDIT_EXEMPTION_ID,
            "available_course_codes": sorted(pool),
        })
        if blocked:
            inputs["quota_blocked_course_codes"] = sorted(blocked)
    return conclusion(plan, code, "credit_limit", passed, message, inputs)
