(function() {
    document.body.dataset.activeRole = "student-profile";

    const page = document.querySelector(".student-profile-page");
    const form = document.getElementById("learningProfileForm");
    const attemptsBody = document.getElementById("courseAttemptsBody");
    const courseAttemptsContainer = document.getElementById("courseAttemptsContainer");
    const addCourseAttemptBtn = document.getElementById("addCourseAttemptBtn");
    const courseCodeList = document.getElementById("courseCodeList");
    const dialog = document.getElementById("courseAttemptDialog");
    const modalForm = document.getElementById("courseAttemptForm");
    const modalCourseSearch = document.getElementById("modalCourseSearch");
    const modalCourseCode = document.getElementById("modalCourseCode");
    const modalGrade = document.getElementById("modalGrade");
    const modalSemesterTaken = document.getElementById("modalSemesterTaken");
    const modalActualTerm = document.getElementById("modalActualTerm");
    const modalAcademicYear = document.getElementById("modalAcademicYear");
    const courseAttemptPreview = document.getElementById("courseAttemptPreview");
    const attemptFilters = document.getElementById("attemptFilters");
    const filterAcademicYear = document.getElementById("filterAcademicYear");
    const filterSemester = document.getElementById("filterSemester");
    const attemptFilterCount = document.getElementById("attemptFilterCount");

    const studentId = page?.dataset.studentId || "";
    const accountName = page?.dataset.accountName || "";
    const courseMap = new Map();
    let courseCatalog = [];
    let cohorts = [];
    let attempts = [];
    let pendingAcademicClass = "";
    let profileExists = false;
    let specializationRequestId = 0;
    let specializationWarningShown = false;
    const attemptsDraftKey = `student-profile-attempts:${studentId}`;

    const NO_SPECIALIZATION = "Chưa chọn chuyên ngành";
    let keepModalOpenAfterAdd = false;
    const PASS_STATUS = "Đạt";
    const FAIL_STATUS = "Chưa đạt";
    const NO_GRADE_STATUSES = new Set(["Miễn", "Không tính điểm", "Đạt"]);

    // Chuyên ngành chỉ lấy từ CTĐT của lớp hành chính (server cấp) và chỉ mở khi đến kỳ chọn chuyên ngành.
    let profileConfig = { specializations: [], fromSemester: 4 };
    try {
        profileConfig = { ...profileConfig, ...JSON.parse(document.getElementById("profileConfig")?.textContent || "{}") };
    } catch (_) {}
    const COHORT_OFFSET = 1958; // năm nhập học 2023 ↔ khóa 65

    init();

    async function init() {
        bindEvents();
        updateSpecializationOptions();
        applySpecializationRule();
        renderSemesterOptions();
        restoreCachedProfile();
        await Promise.all([loadCohorts(), loadStudentProfile()]);
        await loadCourseCatalog();
        renderAttempts();
    }

    function saveAttemptsDraft() {
        try {
            sessionStorage.setItem(attemptsDraftKey, JSON.stringify(attempts));
        } catch (_) {}
    }

    function restoreAttemptsDraft() {
        try {
            const draft = JSON.parse(sessionStorage.getItem(attemptsDraftKey) || "null");
            if (Array.isArray(draft)) attempts = draft.map(normalizeAttempt);
        } catch (_) {}
    }

    function bindEvents() {
        document.getElementById("currentSemester")?.addEventListener("input", () => {
            applySpecializationRule();
        });
        document.getElementById("currentSemester")?.addEventListener("change", () => {
            applySpecializationRule();
        });
        document.getElementById("specialization")?.addEventListener("change", applySpecializationRule);

        filterAcademicYear?.addEventListener("change", renderAttempts);
        filterSemester?.addEventListener("change", renderAttempts);
        addCourseAttemptBtn?.addEventListener("click", openAttemptModal);
        document.getElementById("closeCourseAttemptModal")?.addEventListener("click", closeAttemptModal);
        document.getElementById("cancelCourseAttempt")?.addEventListener("click", closeAttemptModal);
        modalCourseSearch?.addEventListener("input", renderCourseOptions);
        window.bindCourseAttemptKeyboard?.({
            form: modalForm,
            academicYear: modalAcademicYear,
            search: modalCourseSearch,
            courseSelect: modalCourseCode,
            grade: modalGrade,
            submitAndContinue: () => {
                keepModalOpenAfterAdd = true;
                addAttemptFromModal(new Event("submit", { cancelable: true }));
            },
        });
        modalCourseCode?.addEventListener("change", updateAttemptPreview);
        modalGrade?.addEventListener("input", updateAttemptPreview);
        modalAcademicYear?.addEventListener("change", () => {
            syncAcademicTermFields();
            updateAttemptPreview();
        });
        modalForm?.addEventListener("submit", addAttemptFromModal);
        modalForm?.querySelectorAll('input[name="modalStatus"]').forEach((input) => {
            input.addEventListener("change", () => {
                updateModalGradeState();
                updateAttemptPreview();
            });
        });

        form?.addEventListener("submit", submitProfile);
    }

    async function loadCohorts() {
        // Khóa, lớp và ngành chỉ hiển thị (do quản trị viên / Phòng đào tạo quản lý); không cần danh sách chọn.
    }

    function updateAcademicClassOptions(selectedValue = "") {
        if (selectedValue) setValue("academicClass", selectedValue);
        const classCode = document.getElementById("academicClass")?.value || "";
        const view = document.getElementById("classView");
        if (view && classCode) view.value = classCode;
    }

    function updateCohortView() {
        const year = Number(document.getElementById("yearAdmitted")?.value || 0);
        const view = document.getElementById("cohortView");
        if (view) view.value = year ? `Khóa ${year - COHORT_OFFSET} - ${year}` : "";
    }

    async function loadCourseCatalog() {
        try {
            const response = await fetch("/api/students/courses");
            const result = await response.json();
            if (!result.success) throw new Error(result.error || "Không thể tải danh mục học phần.");

            courseCatalog = result.data || [];
            courseMap.clear();
            courseCodeList.innerHTML = "";
            courseCatalog.forEach((course) => {
                const code = String(course.code || "").trim().toUpperCase();
                if (!code) return;
                courseMap.set(code, course);
                const option = document.createElement("option");
                option.value = code;
                option.label = course.name || code;
                courseCodeList.appendChild(option);
            });
            renderCourseOptions();
            renderAttempts();
        } catch (error) {
            showAlert(error.message, "error");
        }
    }

    async function loadStudentProfile() {
        if (!studentId) return;
        try {
            const response = await fetch(`/api/students/${encodeURIComponent(studentId)}`);
            if (response.status === 404) {
                profileExists = false;
                fillNewStudentDefaults();
                return;
            }

            const result = await response.json();
            if (!result.success) throw new Error(result.error || "Không thể tải hồ sơ học tập.");

            profileExists = true;
            fillProfile(result.data);
            cacheProfile(result.data);
        } catch (error) {
            showAlert(error.message, "error");
        }
    }

    function getProfileCacheKey() {
        return `learningProfile:${studentId}`;
    }

    function restoreCachedProfile() {
        if (!studentId) return;
        try {
            const cached = sessionStorage.getItem(getProfileCacheKey());
            if (!cached) return;
            const student = JSON.parse(cached);
            if (student?.student_id) {
                profileExists = true;
                fillProfile(student);
            }
        } catch (error) {
            sessionStorage.removeItem(getProfileCacheKey());
        }
    }

    function cacheProfile(student) {
        if (!studentId || !student) return;
        try {
            sessionStorage.setItem(getProfileCacheKey(), JSON.stringify(student));
        } catch (error) {
            // Cache is only for faster paint; ignore storage limits.
        }
    }

    function fillNewStudentDefaults() {
        setValue("studentId", studentId);
        setValue("studentName", accountName);
        setValue("yearAdmitted", "");
        attempts = [];
        updateSpecializationOptions(NO_SPECIALIZATION);
        applySpecializationRule();
        renderAttempts();
    }

    function fillProfile(student) {
        setValue("studentId", student.student_id);
        setValue("studentName", student.name);
        setValue("yearAdmitted", student.year_admitted);
        setValue("major", student.major);
        updateCohortView();
        renderSemesterOptions();
        updateSpecializationOptions(student.specialization);
        setValue("currentSemester", student.current_semester);
        setValue("studyGoal", student.study_goal);
        updateAcademicClassOptions(student.academic_class);
        applySpecializationRule();

        attempts = (Array.isArray(student.course_attempts) ? student.course_attempts : []).map((attempt) => normalizeAttempt({
            code: attempt.course_code,
            name: attempt.course_name,
            semester_taken: attempt.semester_taken,
            actual_term: attempt.actual_term,
            academic_year: attempt.academic_year,
            attempt_number: attempt.attempt_number,
            grade: attempt.grade,
            status: attempt.status,
            grade_specified: attempt.grade_specified,
        }));
        renderAttempts();
    }

    function setValue(id, value) {
        const element = document.getElementById(id);
        if (element && value !== undefined && value !== null) element.value = value;
    }

    function normalizeSpecializationText(value) {
        return String(value || "").normalize("NFC").trim().toLocaleLowerCase("vi-VN");
    }

    function renderSpecializationOptions(values, selectedValue = "") {
        const specializationSelect = document.getElementById("specialization");
        if (!specializationSelect) return;

        const options = [NO_SPECIALIZATION, ...Array.from(new Set(values || []))];
        specializationSelect.innerHTML = options
            .map((value) => `<option value="${escapeHtml(value)}">${escapeHtml(value)}</option>`)
            .join("");

        const selected = options.find((value) =>
            normalizeSpecializationText(value) === normalizeSpecializationText(selectedValue)
        );
        specializationSelect.value = selected || NO_SPECIALIZATION;
        applySpecializationRule();
    }

    function updateSpecializationOptions(selectedValue = "") {
        renderSpecializationOptions(profileConfig.specializations || [], selectedValue);
    }

    function specializationOpen() {
        const currentSemester = Number(document.getElementById("currentSemester")?.value || 1);
        return (profileConfig.specializations || []).length > 0 && currentSemester >= Number(profileConfig.fromSemester || 4);
    }

    // Ô chuyên ngành chỉ hiện khi CTĐT của lớp có chuyên ngành và sinh viên đã đến kỳ chọn.
    function applySpecializationRule() {
        const field = document.getElementById("specializationField");
        const specializationSelect = document.getElementById("specialization");
        if (!field || !specializationSelect) return;

        const open = specializationOpen();
        field.hidden = !open;
        specializationSelect.disabled = !open;
        const shouldWarn = open && specializationSelect.value === NO_SPECIALIZATION;
        if (shouldWarn && !specializationWarningShown) {
            window.UIComponents?.showAlert(`Sinh viên từ học kỳ ${profileConfig.fromSemester} cần chọn chuyên ngành.`, {
                type: "warning",
                duration: 6000,
            });
        }
        specializationWarningShown = shouldWarn;
    }

    function openAttemptModal() {
        clearModalErrors();
        modalForm.reset();
        renderSemesterOptions();
        renderCourseOptions();
        updateModalGradeState();
        updateAttemptPreview();
        setKeyboardHint("");
        dialog?.showModal();
        modalCourseSearch?.focus();
    }

    function setKeyboardHint(message) {
        const hint = document.getElementById("courseAttemptKeyboardHint");
        if (!hint) return;
        hint.textContent = message || hint.dataset.defaultText || "";
        hint.classList.toggle("is-success", Boolean(message));
    }

    function resetModalForNextCourse() {
        clearModalErrors();
        if (modalCourseSearch) modalCourseSearch.value = "";
        if (modalGrade) modalGrade.value = "";
        renderCourseOptions();
        updateModalGradeState();
        updateAttemptPreview();
        modalCourseSearch?.focus();
    }

    function closeAttemptModal() {
        dialog?.close();
    }

    function renderSemesterOptions() {
        if (!modalAcademicYear || !modalSemesterTaken || !modalActualTerm) return;
        const currentSemester = Number(document.getElementById("currentSemester")?.value || 1);
        const maxSemester = Math.max(1, Math.min(12, currentSemester + 2));
        const options = [];
        const admittedYear = Number(document.getElementById("yearAdmitted")?.value || 0);

        for (let actualTerm = 1; actualTerm <= maxSemester; actualTerm += 1) {
            const semesterTaken = ((actualTerm - 1) % 3) + 1;
            const offset = Math.floor((actualTerm - 1) / 3);
            const academicYear = admittedYear ? `${admittedYear + offset}-${admittedYear + offset + 1}` : "";
            let termName = semesterTaken === 3 ? "Học kỳ 3" : `Học kỳ ${semesterTaken}`;
            let label = academicYear ? `${termName} năm học ${academicYear}` : termName;
            options.push({ actualTerm, semesterTaken, academicYear, label });
        }

        modalAcademicYear.innerHTML = options.map((option) => `
            <option
                value="${escapeHtml(`${option.semesterTaken}:${option.actualTerm}`)}"
                data-semester="${escapeHtml(option.semesterTaken)}"
                data-actual-term="${escapeHtml(option.actualTerm)}"
                data-academic-year="${escapeHtml(option.academicYear)}"
            >${escapeHtml(option.label)}</option>
        `).join("");

        const defaultOption = options[options.length - 1];
        if (defaultOption) modalAcademicYear.value = `${defaultOption.semesterTaken}:${defaultOption.actualTerm}`;
        syncAcademicTermFields();
    }

    function getSemesterLabel(value) {
        const semester = Number(typeof value === "object" ? value?.semester_taken : value);
        if (semester === 1) return "Học kỳ 1";
        if (semester === 2) return "Học kỳ 2";
        if (semester === 3) return "Học kỳ 3";
        return "Chưa xác định";
    }

    function getActualTermLabel(semesterTaken, actualTerm = null) {
        return getSemesterLabel(semesterTaken);
    }

    function syncAcademicTermFields() {
        if (!modalAcademicYear || !modalSemesterTaken || !modalActualTerm) return;
        const selected = modalAcademicYear.selectedOptions?.[0]
            || (modalAcademicYear.selectedIndex >= 0 ? modalAcademicYear.options[modalAcademicYear.selectedIndex] : null);

        let semester = selected?.dataset?.semester;
        let actualTerm = selected?.dataset?.actualTerm;

        if (!semester && modalAcademicYear.value) {
            const parts = modalAcademicYear.value.split(":");
            semester = parts[0];
            actualTerm = parts[1];
        }

        modalSemesterTaken.value = semester || "";
        modalActualTerm.value = actualTerm || "";
    }

    function renderCourseOptions() {
        if (!modalCourseCode) return;
        const query = (modalCourseSearch?.value || "").trim().toLowerCase();
        
        const filtered = courseCatalog.filter((course) => {
            const code = String(course.code || "").toLowerCase();
            const name = String(course.name || "").toLowerCase();
            return !query || code.includes(query) || name.includes(query);
        });

        const optionsHtml = filtered.map((course) => {
            const code = String(course.code || "").toUpperCase();
            return `<option value="${escapeHtml(code)}">${escapeHtml(code)} - ${escapeHtml(course.name || code)}</option>`;
        });

        if (optionsHtml.length === 0) {
            optionsHtml.push(`<option value="">Không tìm thấy học phần phù hợp</option>`);
        }

        modalCourseCode.innerHTML = optionsHtml.join("");
        
        updateAttemptPreview();
    }

    function updateModalGradeState() {
        const status = getSelectedModalStatus();
        const noGrade = NO_GRADE_STATUSES.has(status);
        modalGrade.disabled = noGrade;
        if (noGrade) modalGrade.value = "";
    }

    function updateAttemptPreview() {
        if (!courseAttemptPreview) return;
        const code = modalCourseCode?.value || "";
        const course = courseMap.get(code);
        const credits = course?.credits ?? course?.credit ?? "";
        const termLabel = modalAcademicYear?.selectedOptions?.[0]?.textContent || "";
        courseAttemptPreview.textContent = course
            ? `${code} - ${course.name || code}${credits !== "" ? ` | ${credits} tín chỉ` : ""} | ${termLabel || "Chưa chọn học kỳ thực tế"}`
            : "Chưa chọn học phần";
    }

    function getSelectedModalStatus() {
        return modalForm.querySelector('input[name="modalStatus"]:checked')?.value || "auto";
    }

    function addAttemptFromModal(event) {
        event.preventDefault();
        const keepOpen = keepModalOpenAfterAdd;
        keepModalOpenAfterAdd = false;
        clearModalErrors();

        const code = (modalCourseCode?.value || "").trim().toUpperCase();
        const course = courseMap.get(code);
        const statusChoice = getSelectedModalStatus();
        const rawGrade = String(modalGrade?.value || "").trim().replace(',', '.');
        const grade = Number(rawGrade);

        if (!modalSemesterTaken?.value && modalAcademicYear) {
            syncAcademicTermFields();
        }
        let semesterTaken = Number(modalSemesterTaken?.value || 0);
        let actualTerm = Number(modalActualTerm?.value || 0);
        const selectedOpt = modalAcademicYear?.selectedOptions?.[0]
            || (modalAcademicYear?.selectedIndex >= 0 ? modalAcademicYear.options[modalAcademicYear.selectedIndex] : null);
        let academicYear = selectedOpt?.dataset?.academicYear || "";

        if (!semesterTaken && modalAcademicYear?.value) {
            const parts = modalAcademicYear.value.split(":");
            semesterTaken = Number(parts[0] || 0);
            actualTerm = Number(parts[1] || semesterTaken);
        }

        if (!code || !course) {
            setFieldError(modalCourseCode, "Vui lòng chọn học phần.");
            showAlert("Vui lòng chọn học phần.", "error");
            return;
        }
        if (!semesterTaken) {
            setFieldError(modalAcademicYear, "Vui lòng chọn học kỳ theo năm học.");
            showAlert("Vui lòng chọn học kỳ theo năm học.", "error");
            return;
        }
        if (!NO_GRADE_STATUSES.has(statusChoice) && (rawGrade === "" || Number.isNaN(grade) || grade < 0 || grade > 10)) {
            setFieldError(modalGrade, "Điểm phải từ 0 đến 10.");
            showAlert("Điểm học phần phải từ 0 đến 10.", "error");
            return;
        }

        let finalStatus = "";
        let finalGrade = 0.0;
        let gradeSpecified = false;

        if (statusChoice === "Miễn" || statusChoice === "Không tính điểm" || statusChoice === "Đạt") {
            finalStatus = statusChoice;
            finalGrade = statusChoice === "Đạt" ? 5.0 : 0.0;
            gradeSpecified = false;
        } else {
            finalStatus = grade >= 5.0 ? PASS_STATUS : FAIL_STATUS;
            finalGrade = grade;
            gradeSpecified = true;
        }

        const attemptNumber = attempts.filter((item) => item.code === code).length + 1;

        attempts.push(normalizeAttempt({
            code,
            name: course.name || code,
            semester_taken: semesterTaken,
            actual_term: actualTerm,
            academic_year: academicYear,
            attempt_number: attemptNumber,
            grade: finalGrade,
            status: finalStatus,
            grade_specified: gradeSpecified,
        }));
        renumberAttempts(code);
        // Học phần vừa thêm phải luôn nhìn thấy được, kể cả khi đang lọc theo kỳ khác.
        if (!matchesAttemptFilters(attempts[attempts.length - 1])) clearAttemptFilters();
        renderAttempts();

        if (keepOpen) {
            setKeyboardHint(`✓ Đã thêm ${code} - ${course.name || code}. Nhập môn tiếp theo hoặc Esc để đóng.`);
            resetModalForNextCourse();
            return;
        }
        closeAttemptModal();
        showAlert(`Đã thêm học phần ${course.name || code} thành công!`, "success");
    }

    function normalizeAttempt(attempt) {
        const code = String(attempt.code || "").trim().toUpperCase();
        const semesterTaken = Number(attempt.semester_taken || 0);
        const actualTerm = Number(attempt.actual_term || 0);
        const status = String(attempt.status || FAIL_STATUS);
        return {
            code,
            name: attempt.name || courseMap.get(code)?.name || code,
            semester_taken: semesterTaken,
            actual_term: actualTerm,
            academic_year: attempt.academic_year || "",
            attempt_number: Number(attempt.attempt_number || 1),
            grade: Number(attempt.grade || 0),
            status,
            grade_specified: attempt.grade_specified ?? !NO_GRADE_STATUSES.has(status),
        };
    }

    function renumberAttempts(code) {
        attempts
            .filter((item) => item.code === code)
            .sort((a, b) => {
                const termDiff = Number(a.actual_term || 0) - Number(b.actual_term || 0);
                if (termDiff !== 0) return termDiff;
                return (Number(a.attempt_number || 1) - Number(b.attempt_number || 1));
            })
            .forEach((item, index) => {
                item.attempt_number = index + 1;
            });
    }

    function matchesAttemptFilters(attempt) {
        const year = filterAcademicYear?.value || "";
        const semester = filterSemester?.value || "";
        return (!year || attempt.academic_year === year)
            && (!semester || String(attempt.semester_taken) === semester);
    }

    function clearAttemptFilters() {
        if (filterAcademicYear) filterAcademicYear.value = "";
        if (filterSemester) filterSemester.value = "";
    }

    // Lựa chọn lọc lấy từ chính lịch sử; giá trị đang chọn không còn học phần nào thì quay về "Tất cả".
    function setFilterOptions(select, allLabel, options) {
        if (!select) return;
        const selected = select.value;
        select.innerHTML = [{ value: "", label: allLabel }, ...options]
            .map(({ value, label }) => `<option value="${escapeHtml(value)}">${escapeHtml(label)}</option>`)
            .join("");
        select.value = options.some(({ value }) => value === selected) ? selected : "";
    }

    function updateAttemptFilters() {
        const years = [...new Set(attempts.map((item) => item.academic_year).filter(Boolean))].sort();
        const semesters = [...new Set(attempts.map((item) => item.semester_taken).filter(Boolean))].sort((a, b) => a - b);
        setFilterOptions(filterAcademicYear, "Tất cả năm học", years.map((year) => ({ value: year, label: year })));
        setFilterOptions(filterSemester, "Tất cả học kỳ", semesters.map((semester) => ({ value: String(semester), label: getSemesterLabel(semester) })));
        if (attemptFilters) attemptFilters.hidden = !attempts.length;
    }

    // Thứ tự hiển thị: năm học, học kỳ, mã học phần, lần học; lần học chưa có năm học xếp cuối.
    function compareAttemptsByTerm(a, b) {
        const yearA = String(a.academic_year || "");
        const yearB = String(b.academic_year || "");
        if (Boolean(yearA) !== Boolean(yearB)) return yearA ? -1 : 1;
        return yearA.localeCompare(yearB)
            || Number(a.semester_taken || 0) - Number(b.semester_taken || 0)
            || String(a.code || "").localeCompare(String(b.code || ""), undefined, { numeric: true })
            || Number(a.attempt_number || 1) - Number(b.attempt_number || 1);
    }

    function renderAttempts() {
        updateAttemptFilters();
        if (courseAttemptsContainer) courseAttemptsContainer.innerHTML = "";
        const container = document.getElementById("courseAttemptsBody") || courseAttemptsContainer;
        if (container) container.innerHTML = "";
        
        if (!attempts.length) {
            if (container) container.innerHTML = `<tr><td class="learning-empty" colspan="9">Chưa có lịch sử học phần. Bấm "Thêm học phần" để nhập từng lần học.</td></tr>`;
            return;
        }

        const visibleAttempts = attempts.filter(matchesAttemptFilters);
        if (attemptFilterCount) {
            attemptFilterCount.textContent = visibleAttempts.length === attempts.length
                ? `${attempts.length} học phần`
                : `Hiển thị ${visibleAttempts.length}/${attempts.length} học phần`;
        }
        if (!visibleAttempts.length) {
            if (container) container.innerHTML = `<tr><td class="learning-empty" colspan="9">Không có học phần nào trong năm học, học kỳ đã chọn.</td></tr>`;
            return;
        }

        visibleAttempts
            .sort(compareAttemptsByTerm)
            .forEach((attempt, i) => {
                const originalIndex = attempts.indexOf(attempt);
                const row = document.createElement("tr");
                row.innerHTML = `
                    <td class="col-stt">${i + 1}</td>
                    <td><strong>${escapeHtml(attempt.code)}</strong></td>
                    <td>${escapeHtml(attempt.name)}</td>
                    <td>${escapeHtml(getSemesterLabel(attempt.semester_taken))}</td>
                    <td>${escapeHtml(attempt.academic_year || "-")}</td>
                    <td>Lần ${escapeHtml(attempt.attempt_number)}</td>
                    <td>${escapeHtml(formatGradeDisplay(attempt))}</td>
                    <td><span class="attempt-status-badge ${getStatusClass(attempt.status)}">${escapeHtml(attempt.status)}</span></td>
                    <td><button class="learning-row-remove" type="button" data-index="${originalIndex}" title="Xóa học phần">
                        <svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M3 6h18"></path><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"></path><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"></path></svg>
                    </button></td>
                `;
                if (container) container.appendChild(row);
            });

        if (container) {
            container.querySelectorAll(".learning-row-remove").forEach((button) => {
                button.addEventListener("click", () => {
                    const index = Number(button.dataset.index);
                    const code = attempts[index]?.code;
                    attempts.splice(index, 1);
                if (code) renumberAttempts(code);
                renderAttempts();
                });
            });
        }
    }

    async function submitProfile(event) {
        event.preventDefault();
        clearAllErrors();

        const payload = buildPayload();
        if (!validatePayload(payload)) return;

        try {
            // Dùng mã đăng nhập của phiên (không dùng giá trị ô hiển thị, có thể khác tiền tố) để không bị chặn quyền.
            const url = profileExists ? `/api/students/${encodeURIComponent(studentId)}` : "/api/students";
            const response = await fetch(url, {
                method: profileExists ? "PUT" : "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload),
            });
            const result = await response.json();
            if (!result.success) throw new Error(result.error || "Không thể lưu hồ sơ học tập.");

            profileExists = true;
            fillProfile(result.data);
            cacheProfile(result.data);
            sessionStorage.removeItem(attemptsDraftKey);
            document.dispatchEvent(new CustomEvent("form-drafts:clear", { detail: { form } }));
            showAlert("Đã lưu thành công.", "success");
        } catch (error) {
            showAlert(error.message, "error");
        }
    }

    function buildPayload() {
        return {
            student_id: document.getElementById("studentId").value.trim(),
            name: document.getElementById("studentName").value.trim(),
            year_admitted: Number(document.getElementById("yearAdmitted").value || 2023),
            major: document.getElementById("major").value,
            specialization: document.getElementById("specialization").value,
            study_goal: document.getElementById("studyGoal").value,
            current_semester: Number(document.getElementById("currentSemester").value || 1),
            academic_class: document.getElementById("academicClass").value.trim(),
            courses: attempts.map((attempt) => ({
                code: attempt.code,
                name: attempt.name,
                semester_taken: attempt.semester_taken,
                actual_term: attempt.actual_term,
                academic_year: attempt.academic_year,
                attempt_number: attempt.attempt_number,
                grade: attempt.grade,
                status: attempt.status,
                grade_specified: attempt.grade_specified,
            })),
        };
    }

    function validatePayload(payload) {
        let isValid = true;
        [
            ["studentName", payload.name, "Vui lòng nhập họ và tên."],
            ["currentSemester", payload.current_semester >= 1 && payload.current_semester <= 8, "Học kỳ hiện tại phải từ 1 đến 8."],
            ["specialization", !specializationOpen() || payload.specialization !== NO_SPECIALIZATION, `Sinh viên từ học kỳ ${profileConfig.fromSemester} cần chọn chuyên ngành.`],
        ].forEach(([id, condition, message]) => {
            if (!condition) {
                setFieldError(document.getElementById(id), message);
                isValid = false;
            }
        });

        payload.courses.forEach((course) => {
            if (!courseMap.has(course.code)) isValid = false;
        });

        if (!isValid) showAlert("Vui lòng kiểm tra lại thông tin hồ sơ.", "error");
        return isValid;
    }

    function setFieldError(input, message) {
        if (!input) return;
        input.classList.add("is-invalid");
        const wrapper = input.closest(".learning-field") || input.closest("td");
        const error = wrapper?.querySelector("small");
        if (error) error.textContent = message;
    }

    function clearModalErrors() {
        modalForm?.querySelectorAll(".is-invalid").forEach((item) => item.classList.remove("is-invalid"));
        modalForm?.querySelectorAll("small").forEach((item) => {
            item.textContent = "";
        });
    }

    function clearAllErrors() {
        document.querySelectorAll(".is-invalid").forEach((item) => item.classList.remove("is-invalid"));
        document.querySelectorAll(".learning-field small").forEach((item) => {
            item.textContent = "";
        });
    }

    function getStatusClass(status) {
        if (status === PASS_STATUS || NO_GRADE_STATUSES.has(status)) return "attempt-status-badge--pass";
        return "attempt-status-badge--fail";
    }

    function formatGrade(value) {
        return Number(value || 0).toFixed(1);
    }

    function formatGradeDisplay(attempt) {
        if (attempt.status === "Không tính điểm" || attempt.status === "Miễn") {
            return attempt.status;
        }
        if (attempt.status === "Đạt" && (attempt.grade === 0 || attempt.grade === 0.0 || attempt.grade === "0" || attempt.grade === "0.0" || attempt.grade_specified === false || attempt.grade === undefined || attempt.grade === null)) {
            return "Điểm đạt";
        }
        if (attempt.grade !== undefined && attempt.grade !== null && attempt.grade !== "") {
            return formatGrade(attempt.grade);
        }
        return attempt.status || "-";
    }

    function showAlert(message, type = "info") {
        window.UIComponents?.showAlert(message, { type, duration: 2800 });
    }

    function escapeHtml(value) {
        return String(value ?? "")
            .replaceAll("&", "&amp;")
            .replaceAll("<", "&lt;")
            .replaceAll(">", "&gt;")
            .replaceAll('"', "&quot;")
            .replaceAll("'", "&#039;");
    }
})();
