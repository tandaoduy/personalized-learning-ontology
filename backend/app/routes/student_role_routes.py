"""
Student-facing page routes.
"""

from flask import Blueprint, redirect, render_template, session, url_for, current_app

bp = Blueprint("student_role", __name__, url_prefix="/student")


@bp.route("/dashboard")
def legacy_dashboard():
    """Đường dẫn trang chủ cũ, giữ lại cho bookmark."""
    return redirect(url_for("student_role.dashboard"))

def render_learning_results(student_id, display_name="", parents=(), page_title="Kết quả học tập"):
    """Trang kết quả học tập có in bảng điểm (chỉ đọc), dùng chung cho sinh viên và Phòng Đào tạo.

    parents: các cấp breadcrumb nằm giữa trang chủ và trang này, mỗi cấp là (nhãn, đường dẫn, biểu tượng).
    """
    # Get student data
    student_service = current_app.student_data_service
    student = student_service.get_student(student_id)
    student_data = student.to_dict() if student else None
    if student_data:
        # "Ngành học" hiển thị theo CTĐT được gán cho lớp hành chính của sinh viên.
        student_data["program_name"] = current_app.training_office_service.class_program_name(student_data.get("academic_class"))

    # Get course catalog
    engine = current_app.recommendation_engine
    course_catalog = []
    if engine:
        from backend.app.routes.student_routes import _get_course_catalog
        catalog_dict = _get_course_catalog(engine)
        course_catalog = sorted(catalog_dict.values(), key=lambda x: (x["code"], x["name"]))

    return render_template(
        "student/history.html",
        username=student_id,
        display_name=display_name,
        student_data=student_data,
        course_catalog=course_catalog,
        parents=list(parents),
        page_title=page_title,
    )


@bp.route("/history")
def history():
    """Read-only view of student's learning history."""
    if session.get("role") != "student":
        return redirect(url_for("index"))
    return render_learning_results(session.get("username", ""), session.get("display_name", ""))


@bp.route("")
def dashboard():
    """Student workspace for profile updates and learning-plan generation."""
    if session.get("role") != "student":
        return redirect(url_for("index"))
    
    student_id = session.get("username", "")
    student = current_app.student_data_service.get_student(student_id)
    student_data = student.to_dict() if student else None
    if student_data:
        from backend.app.routes.student_routes import program_credits_of
        student_data["program_credits"] = program_credits_of(student)

    course_catalog = []
    engine = current_app.recommendation_engine
    if engine:
        from backend.app.routes.student_routes import _get_course_catalog
        catalog_dict = _get_course_catalog(engine)
        course_catalog = sorted(catalog_dict.values(), key=lambda item: (item["code"], item["name"]))

    return render_template(
        "student/dashboard.html",
        username=student_id,
        student_data=student_data,
        course_catalog=course_catalog,
    )


@bp.route("/progress")
def progress():
    """Tiến độ học tập: tỷ lệ tín chỉ và tiến độ theo nhóm học phần trong CTĐT."""
    if session.get("role") != "student":
        return redirect(url_for("index"))

    student_id = session.get("username", "")
    student = current_app.student_data_service.get_student(student_id)
    student_data = student.to_dict() if student else None

    course_catalog = []
    engine = current_app.recommendation_engine
    if engine:
        from backend.app.routes.student_routes import _get_course_catalog
        catalog_dict = _get_course_catalog(engine)
        course_catalog = sorted(catalog_dict.values(), key=lambda item: (item["code"], item["name"]))

    return render_template(
        "student/progress.html",
        username=student_id,
        student_data=student_data,
        course_catalog=course_catalog,
    )


def render_program_view(program_id, class_names, notice="", programs=()):
    """Trang xem khung CTĐT (chỉ đọc) cho sinh viên và cố vấn; chỉ đưa ra trình duyệt các lớp người xem được biết."""
    from backend.app.services.program_art import program_art
    detail = None
    if program_id:
        detail = current_app.training_office_service.program_detail(program_id)
        for key in ("classes", "classes_count", "students_count"):
            detail.pop(key, None)
    info = (detail or {}).get("info") or {}
    return render_template(
        "program_readonly.html",
        detail=detail,
        class_names=class_names,
        notice=notice,
        programs=list(programs),
        program_art=program_art({"name": detail["name"], "major_name": info.get("major_name"),
                                 "major_code": info.get("major_code")}) if detail else "p-general",
    )


@bp.route("/program")
def program():
    """Khung chương trình đào tạo mà sinh viên đang theo học."""
    if session.get("role") != "student":
        return redirect(url_for("index"))
    student = current_app.student_data_service.get_student(session.get("username", ""))
    program_id = current_app.training_office_service.student_program_id(
        student.student_id, student.academic_class) if student else None
    if not program_id:
        return render_program_view(None, [], "Bạn chưa được gán chương trình đào tạo. Hãy liên hệ Phòng Đào tạo hoặc cố vấn học tập.")
    return render_program_view(program_id, [student.academic_class] if student.academic_class else [])


@bp.route("/profile")
def profile():
    """Student profile and course-history entry page."""
    if session.get("role") != "student":
        return redirect(url_for("index"))
    
    from flask import current_app
    engine = current_app.recommendation_engine
    cohorts_data = []
    if engine:
        cohorts_data = [
            cohort for cohort in getattr(engine, "cohorts", [])
            if cohort.get("code") in {"K65", "K66", "K67"}
        ]

    from backend.app.services.student_profile_policy import SPECIALIZATION_FROM_SEMESTER, program_specializations
    student = current_app.student_data_service.get_student(session.get("username", ""))
    class_name = student.academic_class if student else ""
    program_name = current_app.training_office_service.class_program_name(class_name) if class_name else None
    return render_template(
        "student/profile.html", cohorts=cohorts_data,
        class_name=class_name if class_name and class_name != "Chưa xếp lớp" else "",
        program_name=program_name or (student.major if student else ""),
        specializations=program_specializations(engine, student) if engine else [],
        specialization_from_semester=SPECIALIZATION_FROM_SEMESTER,
    )


def _academic_term(year_admitted, program_semester):
    """Map the n-th semester of the programme to (term in year, academic year).

    Semester 1 starts in the admission year; each academic year has 2 terms.
    """
    n = max(int(program_semester or 1), 1)
    start = int(year_admitted) + (n - 1) // 2
    return {
        "index": n,
        "term": 1 if n % 2 else 2,
        "year": f"{start}–{start + 1}",
    }


DEFAULT_TARGET_CREDITS = 15
# Engine priority tiers that must be studied next term to stay on schedule.
DUE_TIERS = {"retake", "mandatory_overdue", "mandatory_on_time"}


def _credit_defaults(student):
    """Default target credits per goal, derived from the engine's eligible pool.

    "Đúng tiến độ" must at least cover every due course (retake, overdue or
    on-time mandatory); otherwise the plan would have to drop one of them.
    """
    engine = getattr(current_app, "recommendation_engine", None)
    if engine is None:
        return None
    try:
        eligible, _, _, _ = engine.get_eligible_courses(student)
    except Exception:  # page must still render without a hint
        current_app.logger.exception("credit defaults unavailable for %s", student.student_id)
        return None
    low = int(current_app.config.get("REGISTER_MIN_CREDITS", 10))
    high = int(current_app.config.get("REGISTER_MAX_CREDITS", 27))
    clamp = lambda n: max(low, min(high, int(round(n))))
    due = [c for c in eligible if c.priority_tier in DUE_TIERS]
    due_credits = sum(c.credits for c in due)
    pool_credits = sum(c.credits for c in eligible)
    on_time = clamp(max(due_credits, min(DEFAULT_TARGET_CREDITS, pool_credits)))
    return {
        "on_time": on_time,
        "accelerated": clamp(max(on_time, pool_credits)),
        "due_credits": due_credits,
        "due_count": len(due),
        "min": low,
        "max": high,
    }


def plan_context(student):
    """Thông tin học kỳ và tín chỉ mặc định cho khu vực sinh kế hoạch (trang sinh viên và trang cố vấn)."""
    if not student:
        return {"term": None, "credit_plan": None}
    return {
        "term": {
            "current": _academic_term(student.year_admitted, student.current_semester),
            "next": _academic_term(student.year_admitted, student.next_semester()),
            "credits": student.total_credits_accumulated,
        },
        "credit_plan": _credit_defaults(student),
    }


@bp.route("/plan")
def plan():
    """Student recommendation and roadmap page."""
    if session.get("role") != "student":
        return redirect(url_for("index"))
        
    student_id = session.get("username", "")
    student = current_app.student_data_service.get_student(student_id)
    return render_template(
        "student/plan.html",
        username=student_id,
        display_name=session.get("display_name", ""),
        **plan_context(student),
    )
