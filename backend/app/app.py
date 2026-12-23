"""
Ứng dụng Flask cho hệ thống gợi ý kế hoạch học tập.
"""

import logging
import os
import re
import sys
import time

from flask import Flask, abort, current_app, jsonify, redirect, render_template, request, session, url_for

# Thêm thư mục gốc vào `sys.path` để nhập các mô-đun nội bộ.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from backend.app.config import Config
from backend.app.services.explanation_generator import ExplanationGenerator
from backend.app.services.progress_risk_analyzer import ProgressRiskAnalyzer
from backend.app.services.recommendation_engine import RecommendationEngine
from backend.app.services.student_data_service import StudentDataService
from backend.app.services.program_art import program_art
from backend.app.services.training_office_service import TrainingOfficeService
from backend.app.services.admin_account_service import AdminAccountService


def create_app():
    """Nhà máy khởi tạo ứng dụng Flask."""
    app = Flask(
        __name__,
        template_folder="templates",
        static_folder="static",
    )

    app.config.from_object(Config)
    if not app.config.get("SECRET_KEY"):
        raise RuntimeError("SECRET_KEY phải được đặt khi chạy ngoài môi trường phát triển.")

    # Giữ phản hồi JSON dễ đọc trên demo và không tự sắp xếp khóa.
    try:
        app.json.ensure_ascii = False
        app.json.sort_keys = False
    except Exception:
        pass

    app.logger.setLevel(logging.INFO)

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        if request.path.startswith("/api/") and request.path != "/api/health":
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    # Khởi tạo các dịch vụ nền.
    app.student_data_service = StudentDataService(
        json_path=Config.STUDENT_DATA_JSON,
        csv_path=Config.STUDENT_DATA_CSV,
    )

    # Khởi tạo bộ máy gợi ý, nạp ontology theo kiểu lười nếu cần.
    try:
        app.recommendation_engine = RecommendationEngine(
            ontology_path=Config.ONTOLOGY_PATH,
            beam_width=Config.BEAM_WIDTH,
            max_credits=Config.REGISTER_MAX_CREDITS,
            min_credits=Config.REGISTER_MIN_CREDITS,
            heuristic_weights={
                "debt": Config.WEIGHT_DEBT,
                "link": Config.WEIGHT_LINK,
                "delay": Config.WEIGHT_DELAY,
            },
            elective_quotas=Config.ELECTIVE_QUOTAS,
        )
    except Exception as exc:
        print(f"Cảnh báo: lỗi khi khởi tạo RecommendationEngine: {exc}")
        print("Bộ máy sẽ được khởi tạo ở lần yêu cầu đầu tiên.")
        app.recommendation_engine = None

    # Khởi tạo evidence service cho agent pipeline
    try:
        from backend.app.services.ontology_evidence_service import OntologyEvidenceService
        from backend.app.services.agent_run_store import AgentRunStore
        from backend.app.agent import AgentOrchestrator

        app.ontology_evidence_service = OntologyEvidenceService(
            Config.ONTOLOGY_PATH, graph=getattr(app.recommendation_engine, "graph", None))
        app.agent_orchestrator = AgentOrchestrator()
        app.agent_run_store = AgentRunStore(Config.AGENT_RUN_STORE)
        print("Agent pipeline initialized successfully")
    except Exception as exc:
        print(f"Cảnh báo: lỗi khi khởi tạo agent pipeline components: {exc}")
        app.ontology_evidence_service = None
        app.agent_orchestrator = None
        app.agent_run_store = None

    app.explanation_generator = ExplanationGenerator()
    app.progress_risk_analyzer = ProgressRiskAnalyzer(app.recommendation_engine)
    app.admin_account_service = AdminAccountService(os.path.join(Config.BASE_DIR, "data", "accounts.json"), os.path.join(Config.BASE_DIR, "data", "admin_audit.json"))
    app.training_office_service = TrainingOfficeService(Config.ONTOLOGY_PATH, os.path.join(Config.BASE_DIR, "data"), Config.AGENT_RUN_STORE,
                                    Config.ONTOLOGY_MAX_VERSIONS)

    import threading
    _reload_state = {"dirty": False}
    _reload_lock = threading.Lock()

    def _reload_now():
        from backend.app.services.ontology_evidence_service import OntologyEvidenceService
        # Build everything first, then swap, so requests never see a half-loaded state.
        engine = RecommendationEngine(Config.ONTOLOGY_PATH, Config.BEAM_WIDTH, Config.REGISTER_MAX_CREDITS,
            Config.REGISTER_MIN_CREDITS, elective_quotas=Config.ELECTIVE_QUOTAS)
        evidence = OntologyEvidenceService(Config.ONTOLOGY_PATH, graph=getattr(engine, "graph", None))
        analyzer = ProgressRiskAnalyzer(engine)
        app.recommendation_engine, app.ontology_evidence_service, app.progress_risk_analyzer = engine, evidence, analyzer

    def reload_ontology_services(background=False):
        """Activate the newly published ontology for future requests only.

        background=True is lazy: it just marks the engine stale. Parsing 35 MB is CPU-bound and
        would starve the training-office pages (GIL), so it happens on the next request that
        actually needs the recommendation engine.
        """
        if not background:
            return _reload_now()
        with _reload_lock:
            _reload_state["dirty"] = True

    _STALE_OK_PREFIXES = ("/static", "/training-office", "/api/training-office", "/admin", "/api/admin",
                          "/api/auth", "/api/health", "/components", "/favicon")

    @app.before_request
    def _refresh_stale_engine():
        if not _reload_state["dirty"] or request.path.startswith(_STALE_OK_PREFIXES):
            return
        with _reload_lock:
            if not _reload_state["dirty"]:
                return
            _reload_now()
            _reload_state["dirty"] = False

    app.reload_ontology_services = reload_ontology_services
    if "pytest" not in sys.modules:
        app.training_office_service.warm_up()

    # Đăng ký các blueprint cho API.
    from backend.app.routes import (
        admin_routes,
        advisor_role_routes,
        agent_routes,
        auth_routes,
        qa_routes,
        recommendation_routes,
        student_role_routes,
        training_office_routes,
        student_routes,
    )

    app.register_blueprint(auth_routes.bp)
    app.register_blueprint(student_routes.bp)
    app.register_blueprint(recommendation_routes.bp)
    app.register_blueprint(student_role_routes.bp)
    app.register_blueprint(advisor_role_routes.bp)
    app.register_blueprint(advisor_role_routes.api_bp)
    app.register_blueprint(agent_routes.bp)
    app.register_blueprint(qa_routes.bp)
    app.register_blueprint(training_office_routes.bp)
    app.register_blueprint(admin_routes.bp)

    advisor_student_paths = (
        re.compile(r"^/api/students/([^/]+)$"),
        re.compile(r"^/api/students/([^/]+)/progress$"),
        re.compile(r"^/api/advisor/(?:consultations|risk-analysis)/([^/]+)$"),
        re.compile(r"^/students/([^/]+)/[^/]+$"),
        re.compile(r"^/advisor/student-report/([^/]+)$"),
    )
    advisor_body_paths = {
        "/api/recommendations", "/api/recommend", "/api/agent/recommendations",
        "/api/advisor/validate-plan", "/api/advisor/consultations", "/api/advisor/evaluations",
        "/api/qa/ask",
    }
    student_catalog_names = {"courses", "majors", "specializations", "cohorts", "next-id", "academic-classes"}

    def advisor_scope_denied(path):
        """Cố vấn chỉ được thao tác trên sinh viên thuộc lớp được Phòng Đào tạo phân công."""
        from backend.app.services.advisor_scope import class_in_scope
        student_id = None
        for pattern in advisor_student_paths:
            match = pattern.match(path)
            if match and match.group(1) not in student_catalog_names | {"new"}:
                student_id = match.group(1)
                break
        if student_id is None and path in advisor_body_paths and request.method in {"POST", "PUT"}:
            student_id = str((request.get_json(silent=True) or {}).get("student_id") or "").strip() or None
        if student_id is None:
            return None
        student = app.student_data_service.get_student(student_id)
        if student is None or class_in_scope(student.academic_class):
            return None
        if path.startswith("/api/"):
            return jsonify({"success": False, "error": "Sinh viên này không thuộc lớp bạn được phân công phụ trách."}), 403
        return redirect(url_for("advisor_role.students"))

    @app.before_request
    def reject_sql_input():
        """Từ chối mọi yêu cầu ghi có chứa mã SQL trong JSON, form hoặc query string."""
        from backend.app.services.input_guard import find_sql_injection
        if request.path.startswith("/static"):
            return None
        payloads = [request.args.to_dict(flat=False)]
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            payloads.append(request.get_json(silent=True))
            payloads.append(request.form.to_dict(flat=False))
        for payload in payloads:
            field = find_sql_injection(payload) if payload else None
            if field:
                message = f"Trường \"{field}\" chứa nội dung không hợp lệ (giống mã SQL)."
                if request.path.startswith("/api/") or request.is_json:
                    return jsonify({"success": False, "error": message}), 400
                abort(400, description=message)
        return None

    @app.before_request
    def enforce_role_access():
        """Chặn truy cập trực tiếp vào khu vực theo vai trò."""
        path = request.path.rstrip("/") or "/"
        role = session.get("role")

        if path == "/students" or path.startswith("/students/"):
            if role not in {"student", "advisor"}:
                return redirect(url_for("index"))

        if (path == "/student" or path.startswith("/student/")) and role != "student":
            return redirect(url_for("index"))

        if (path == "/advisor" or path.startswith("/advisor/")) and role != "advisor":
            return redirect(url_for("index"))

        if path == "/admin" or path.startswith("/admin/"):
            if role != "admin":
                return redirect(url_for("index"))

        if role == "advisor":
            denied = advisor_scope_denied(path)
            if denied is not None:
                return denied
            # Cố vấn chỉ xem hồ sơ của sinh viên đã có, không được cập nhật.
            if request.method == "PUT" and path.startswith("/api/students/"):
                return jsonify({"success": False, "error": "Cố vấn học tập không được cập nhật hồ sơ sinh viên."}), 403
            edit_page = re.match(r"^/students/([^/]+)/edit$", path)
            if edit_page:
                return redirect(url_for("advisor_role.profile", id=edit_page.group(1)))

        if not path.startswith("/api/"):
            return None
        if path.startswith("/api/auth/") or path == "/api/health":
            return None
        if path.startswith("/api/training-office/") and role not in {"training_office", "admin"}:
            return jsonify({"success": False, "error": "Chỉ Phòng Đào tạo hoặc quản trị viên được phép truy cập."}), 403
        if role not in {"student", "advisor", "training_office", "admin"}:
            return jsonify({"success": False, "error": "Bạn cần đăng nhập để truy cập tài nguyên này."}), 401
        if path.startswith("/api/admin/") and role != "admin":
            return jsonify({"success": False, "error": "Chỉ quản trị viên được phép truy cập."}), 403
        if role == "admin" and not path.startswith(("/api/admin/", "/api/training-office/")):
            return jsonify({"success": False, "error": "Quản trị viên chỉ được dùng chức năng quản trị tài khoản và chương trình đào tạo."}), 403
        if path.startswith("/api/advisor/") and role != "advisor":
            return jsonify({"success": False, "error": "Chỉ cố vấn học tập được phép truy cập."}), 403
        if path.startswith("/api/students") and role == "student":
            own_student_path = f"/api/students/{session.get('username', '')}"
            catalog_paths = {
                "/api/students/courses",
                "/api/students/majors",
                "/api/students/specializations",
                "/api/students/cohorts",
            }
            if not (
                (path == own_student_path and request.method in {"GET", "PUT"})
                or (path == own_student_path + "/progress" and request.method == "GET")
                or (path in catalog_paths and request.method == "GET")
            ):
                return jsonify({"success": False, "error": "Bạn không có quyền truy cập dữ liệu sinh viên này."}), 403
        return None

    # Đăng ký các route giao diện sau khi đã đăng ký blueprint.
    @app.route("/")
    def index():
        """Trang chủ."""
        if session.get("role") == "student":
            return redirect(url_for("student_role.dashboard"))
        if session.get("role") == "advisor":
            return redirect(url_for("advisor_role.dashboard"))
        if session.get("role") == "training_office":
            return redirect("/training-office")
        if session.get("role") == "admin":
            return redirect("/admin")
        return render_template("index.html")

    @app.route("/account")
    def account_page():
        """Trang ho so tai khoan va doi mat khau."""
        if not session.get("role"):
            return redirect(url_for("index"))
        return render_template("account.html")

    ADMIN_SECTIONS = {
        "students": ("Tài khoản sinh viên", "Tạo tài khoản đăng nhập cho sinh viên, xem thông tin, khóa hoặc mở khóa."),
        "advisors": ("Cố vấn học tập", "Tạo tài khoản cố vấn, xem thông tin, khóa hoặc mở khóa."),
        "training-office": ("Phòng đào tạo", "Tạo tài khoản Phòng đào tạo, xem thông tin, khóa hoặc mở khóa."),
        "classes": ("Quản lý lớp hành chính", "Tạo lớp hành chính và chọn khoa/trường quản lý lớp."),
    }

    @app.route("/admin")
    def admin_page():
        if session.get("role") != "admin":
            return redirect(url_for("index"))
        return render_template("admin/home.html")

    @app.route("/admin/<section>")
    def admin_section_page(section):
        if session.get("role") != "admin":
            return redirect(url_for("index"))
        if section not in ADMIN_SECTIONS:
            abort(404)
        title, description = ADMIN_SECTIONS[section]
        return render_template("admin/dashboard.html", section=section, section_title=title, section_description=description,
                               staff_role={"advisors": "advisor", "training-office": "training_office"}.get(section))

    @app.route("/training-office")
    def training_office_page():
        if session.get("role") != "training_office":
            return redirect(url_for("index"))
        return render_template("training_office/home.html")

    @app.route("/training-office/versions")
    def training_office_versions():
        if session.get("role") not in {"training_office", "admin"}:
            return redirect(url_for("index"))
        return render_template("training_office/versions.html")

    @app.route("/training-office/<workspace>")
    def training_office_workspace(workspace):
        if session.get("role") not in {"training_office", "admin"}:
            return redirect(url_for("index"))
        pages = {
            "relations": ("Quản lý học phần", "Tra cứu, cập nhật tín chỉ và các quan hệ học phần trong ontology."),
            "programs": ("Chương trình đào tạo", "Tạo, cập nhật và lưu trữ chương trình đào tạo."),
            "students": (("Xếp lớp sinh viên", "Xếp sinh viên vào lớp hành chính hoặc chuyển lớp; xem bảng điểm.") if session.get("role") == "admin"
                         else ("Tra cứu sinh viên", "Tìm kiếm sinh viên, xem lớp hành chính và bảng điểm.")),
            "classes": ("Gán chương trình cho lớp", "Chọn chương trình đào tạo cho từng lớp hành chính; toàn bộ sinh viên của lớp sẽ theo chương trình đó."),
            "assignments": ("Phân công cố vấn", "Quản lý cố vấn phụ trách theo lớp hành chính."),
        }
        if workspace not in pages:
            abort(404)
        title, description = pages[workspace]
        return render_template("training_office/dashboard.html", workspace=workspace,
                               workspace_title=title, workspace_description=description,
                               course_catalog=app.training_office_service.list_courses() if workspace == "relations" else [],
                               course_form_options=app.training_office_service.course_form_options() if workspace == "relations" else {})

    @app.route("/training-office/students/<student_id>")
    def training_office_student_results(student_id):
        """Bảng điểm của một sinh viên, xem và in như trang kết quả học tập của sinh viên."""
        if session.get("role") not in {"training_office", "admin"}:
            return redirect(url_for("index"))
        student = app.student_data_service.get_student(student_id)
        if student is None:
            abort(404)
        list_title = "Xếp lớp sinh viên" if session.get("role") == "admin" else "Tra cứu sinh viên"
        return student_role_routes.render_learning_results(
            student.student_id, student.name or "", [(list_title, "/training-office/students", "search")], "Bảng điểm sinh viên")

    @app.route("/training-office/programs/<program_id>/view", endpoint="training_office_program_view",
               defaults={"template": "training_office/program_view.html"})
    @app.route("/training-office/programs/<program_id>", defaults={"template": "training_office/program_editor.html"})
    def training_office_program_editor(program_id, template):
        """Trang riêng của một CTĐT: nhập khung (khối kiến thức, học phần, học kỳ, X tự chọn) hoặc chỉ xem (/view)."""
        if session.get("role") not in {"training_office", "admin"}:
            return redirect(url_for("index"))
        program = next((p for p in app.training_office_service.list_programs()
                        if str(p.get("program_id", "")).upper() == program_id.upper()), None)
        if program is None:
            abort(404)
        return render_template(template, program=program, program_art=program_art(program))

    @app.route("/components")
    def components_page():
        """Trang kiểm thử các UI components dùng chung."""
        if not app.debug:
            abort(404)
        return render_template("components.html")

    @app.route("/components/<component_name>")
    def component_detail_page(component_name):
        """Trang kiểm thử từng UI component."""
        if not app.debug:
            abort(404)
        allowed_components = {
            "alert",
            "avatar",
            "badge",
            "button",
            "card",
            "dropdown",
            "form-layout",
            "modal-dialog",
            "navbar",
            "radio-group",
            "sidebar",
            "table",
            "tabs",
            "toggle",
            "sign-in-registration",
        }
        if component_name not in allowed_components:
            return render_template("components.html", missing_component=component_name), 404
        return render_template("components/detail.html", component_name=component_name)

    @app.route("/students")
    def students_page():
        """Trang sinh viên với giao diện gợi ý."""
        current_app.logger.info("Đã truy cập route /students")
        return render_template("students.html")

    @app.route("/students/new")
    def create_student_page():
        """Trang thêm sinh viên mới."""
        return render_template("add_student.html")

    @app.route("/students/<student_id>/edit")
    def edit_student_page(student_id):
        """Trang chỉnh sửa sinh viên."""
        return render_template("add_student.html", edit_student_id=student_id)

    @app.route("/students/<student_id>/course-history")
    def student_course_history_page(student_id):
        """Trang chi tiết lịch sử học phần của sinh viên."""
        student = app.student_data_service.get_student(student_id)
        if not student:
            return render_template(
                "student_course_history.html",
                student=None,
                error=f"Không tìm thấy sinh viên {student_id}",
                passed_rows=[],
                failed_rows=[],
            ), 404

        engine = getattr(app, "recommendation_engine", None)
        course_data = getattr(engine, "course_data", {}) if engine is not None else {}

        # Ưu tiên dùng course_attempts để hiển thị đầy đủ lịch sử (học lại, cải thiện điểm)
        if student.course_attempts:
            all_rows = []
            for attempt in student.course_attempts:
                info = course_data.get(attempt.course_code, {}) if isinstance(course_data, dict) else {}
                all_rows.append({
                    "code": attempt.course_code,
                    "name": info.get("name") or attempt.course_name or attempt.course_code,
                    "credits": info.get("credit") if info else None,
                    "grade": attempt.grade,
                    "status": attempt.status,
                    "grade_specified": attempt.grade_specified,
                    "semester_taken": attempt.semester_taken if attempt.semester_taken else None,
                    "attempt_number": attempt.attempt_number,
                })
            all_rows.sort(key=lambda x: (x["code"], x["attempt_number"]))
            passed_rows = [r for r in all_rows if r["status"] in ("Đạt", "Miễn", "Không tính điểm")]
            failed_rows = [r for r in all_rows if r["status"] not in ("Đạt", "Miễn", "Không tính điểm")]
        else:
            # Tương thích ngược với dữ liệu cũ chưa có course_attempts
            def build_rows(codes, default_status_label):
                rows = []
                for code in codes:
                    info = course_data.get(code, {}) if isinstance(course_data, dict) else {}
                    status_label = getattr(student, "course_statuses", {}).get(code) or default_status_label
                    specified = getattr(student, "course_grade_specified", {}).get(code, True)
                    rows.append({
                        "code": code,
                        "name": info.get("name") or code,
                        "credits": info.get("credit") if info else None,
                        "grade": student.course_grades.get(code) if student.course_grades else None,
                        "status": status_label,
                        "grade_specified": specified,
                        "semester_taken": None,
                        "attempt_number": 1,
                    })
                return rows
            passed_rows = build_rows(student.passed_courses or [], "Đạt")
            failed_rows = build_rows(student.failed_courses or [], "Chưa đạt")
            all_rows = (passed_rows or []) + (failed_rows or [])

        # Sắp xếp theo mã học phần, rồi theo lần học
        all_rows.sort(key=lambda x: (x["code"], x.get("attempt_number", 1)))
        total_rows = len(all_rows)

        allowed_page_sizes = (10, 20, 50, 100)
        per_page_value = str(request.args.get("per_page", "10")).strip().lower()
        if per_page_value == "all":
            page_size = max(total_rows, 1)
        else:
            try:
                page_size = int(per_page_value)
            except (TypeError, ValueError):
                page_size = 10
            if page_size not in allowed_page_sizes:
                page_size = 10

        page = request.args.get("page", 1, type=int) or 1
        if page < 1:
            page = 1

        total_pages = max(1, (total_rows + page_size - 1) // page_size)
        if page > total_pages:
            page = total_pages

        start_index = (page - 1) * page_size
        end_index = start_index + page_size
        paged_rows = all_rows[start_index:end_index]

        display_from = 0 if total_rows == 0 else (start_index + 1)
        display_to = min(start_index + len(paged_rows), total_rows)

        # Tạo danh sách số trang gọn, chèn dấu ba chấm bằng `None`.
        page_numbers = []
        if total_pages <= 7:
            page_numbers = list(range(1, total_pages + 1))
        else:
            candidates = {1, total_pages, page, page - 1, page + 1}
            candidates = sorted([p for p in candidates if 1 <= p <= total_pages])
            last = None
            for p in candidates:
                if last is not None and p - last > 1:
                    page_numbers.append(None)  # dấu ba chấm
                page_numbers.append(p)
                last = p

        return render_template(
            "student_course_history.html",
            student=student,
            error=None,
            passed_rows=passed_rows,
            failed_rows=failed_rows,
            paged_rows=paged_rows,
            page=page,
            page_size=page_size,
            per_page_value=per_page_value,
            total_rows=total_rows,
            total_pages=total_pages,
            start_index=start_index,
            display_from=display_from,
            display_to=display_to,
            page_numbers=page_numbers,
            base_url=f"/students/{student.student_id}/course-history",
        )

    @app.route("/api/health")
    def health_check():
        """Endpoint kiểm tra nhanh trạng thái hệ thống."""
        engine = getattr(app, "recommendation_engine", None)
        student_service = getattr(app, "student_data_service", None)
        student_count = 0
        if student_service is not None:
            try:
                student_count = len(student_service.get_all_students())
            except Exception as exc:
                app.logger.warning("Không thể nạp danh sách sinh viên khi kiểm tra trạng thái: %s", exc)

        return jsonify({
            "success": True,
            "data": {
                "status": "ok",
                "student_service_ready": student_service is not None,
                "recommendation_engine_ready": engine is not None,
                "ontology_loaded": bool(engine and getattr(engine, "course_data", None)),
                "course_count": len(getattr(engine, "course_data", {}) or {}),
                "specialization_count": len(getattr(engine, "specializations_map", {}) or {}),
                "student_count": student_count,
            }
        })

    @app.route("/api/debug/pipeline/<student_id>")
    def debug_pipeline(student_id):
        """Endpoint gỡ lỗi đầu-cuối để chứng minh luồng chạy thật."""
        if not app.debug:
            abort(404)
        if session.get("role") != "advisor":
            return jsonify({"success": False, "error": "Chỉ cố vấn học tập được phép truy cập."}), 403
        started_at = time.perf_counter()
        engine = getattr(app, "recommendation_engine", None)
        student = app.student_data_service.get_student(student_id)

        if student is None:
            return jsonify({
                "success": False,
                "error": f"Không tìm thấy sinh viên {student_id}",
            }), 404

        if engine is None:
            return jsonify({
                "success": False,
                "error": "Bộ máy gợi ý chưa sẵn sàng",
            }), 500

        result = engine.get_recommendation(student)
        elapsed_ms = round((time.perf_counter() - started_at) * 1000, 2)
        result.processing_time_ms = elapsed_ms

        return jsonify({
            "success": True,
            "data": {
                "student": student.to_dict(),
                "course_count": len(getattr(engine, "course_data", {}) or {}),
                "eligible_count": result.total_eligible_count,
                "recommended_count": result.total_recommended_count,
                "total_recommended_credits": result.total_recommended_credits,
                "processing_time_ms": elapsed_ms,
                "result": result.to_dict(),
            }
        })

    return app


# Tạo ứng dụng Flask.
app = create_app()


@app.errorhandler(404)
def not_found_error(error):
    return jsonify({"success": False, "error": "Không tìm thấy tài nguyên"}), 404


@app.errorhandler(500)
def internal_error(error):
    return jsonify({"success": False, "error": "Lỗi máy chủ nội bộ"}), 500


if __name__ == "__main__":
    app.run(
        debug=app.config["DEBUG"],
        port=5000,
        use_reloader=app.config["DEBUG"],
    )
