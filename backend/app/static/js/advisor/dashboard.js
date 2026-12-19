/**
 * ADVISOR WORKSPACE CONTROLLER
 * Handles all 9 core advisor functionalities across standalone dedicated pages.
 */

window.AdvisorWorkspace = (function() {
    let studentsList = [];
    let selectedStudent = null;
    let currentScenario = 'standard';
    let recommendationData = null;
    let currentCompareIndex = 0;
    let selectedCourses = new Set();
    let courseMap = new Map();
    const STUDENTS_CACHE_KEY = 'advisor.students.list.v1';
    const STATS_CACHE_KEY = 'advisor.stats.v1';
    const PLAN_DRAFT_KEY = 'advisor.plan.draft.v1';
    const STUDENTS_CACHE_TTL = 24 * 60 * 60 * 1000;

    function getPersistentStudentsCacheKey() {
        const cacheUser = document.body.dataset.cacheUser || 'advisor';
        return `${STUDENTS_CACHE_KEY}.${cacheUser}`;
    }

    function readPersistentStudentsCache() {
        try {
            const cached = JSON.parse(localStorage.getItem(getPersistentStudentsCacheKey()) || 'null');
            if (!cached || !Array.isArray(cached.data)) return null;
            if (Date.now() - Number(cached.savedAt || 0) > STUDENTS_CACHE_TTL) return null;
            return cached.data;
        } catch (_) {
            return null;
        }
    }

    function writePersistentStudentsCache(data) {
        try {
            localStorage.setItem(getPersistentStudentsCacheKey(), JSON.stringify({
                savedAt: Date.now(),
                data,
            }));
        } catch (_) {
            // Network loading remains available when browser storage is unavailable.
        }
    }

    function escapeHtml(unsafe) {
        return String(unsafe ?? '').replace(/[&<>'"]/g, char => ({
            '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;'
        }[char]));
    }

    function readSessionCache(key) {
        try {
            return JSON.parse(sessionStorage.getItem(key) || 'null');
        } catch (_) {
            return null;
        }
    }

    function writeSessionCache(key, value) {
        try {
            sessionStorage.setItem(key, JSON.stringify(value));
        } catch (_) {
            // The application still works when browser storage is unavailable.
        }
    }

    // Mọi bảng học phần đều xếp theo mã học phần.
    function byCourseCode(a, b) {
        return String(a.course_code || a.code || '').localeCompare(String(b.course_code || b.code || ''), undefined, { numeric: true });
    }

    function getActiveRecommendedCourses() {
        if (!recommendationData) return [];
        const plan = getActiveRecommendationPlan();
        return Array.isArray(plan?.recommended_courses) ? plan.recommended_courses : [];
    }

    function getActiveRecommendationPlan() {
        if (!recommendationData) return null;
        return Array.isArray(recommendationData.plans)
            ? recommendationData.plans[currentCompareIndex]
            : recommendationData;
    }

    async function validateAdvisorPlanCourses(courses) {
        if (!selectedStudent) {
            return { success: false, error: 'Chưa chọn sinh viên để kiểm tra điều kiện học vụ.' };
        }
        try {
            const response = await fetch('/api/advisor/validate-plan', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    student_id: selectedStudent.student_id,
                    recommended_courses: courses,
                }),
            });
            const result = await response.json();
            return {
                success: response.ok && result.success,
                error: result.error || 'Không thể kiểm tra điều kiện học vụ.',
                data: result.data,
            };
        } catch (error) {
            console.error('Plan validation failed:', error);
            return { success: false, error: 'Không thể kết nối đến máy chủ để kiểm tra điều kiện học vụ.' };
        }
    }

    function savePlanDraft() {
        if (!selectedStudent) return;
        const courses = getActiveRecommendedCourses()
            .filter(course => selectedCourses.has(course.course_code));
        const totalCredits = courses.reduce((sum, course) => sum + Number(course.credits || 0), 0);
        const notes = document.getElementById('planConfirmNotes')?.value || '';

        writeSessionCache(PLAN_DRAFT_KEY, {
            student_id: selectedStudent.student_id,
            student_name: selectedStudent.name || '',
            scenario: currentScenario,
            scenario_name: getActiveRecommendationPlan()?.summary_metrics?.plan_name || '',
            courses,
            selected_course_codes: Array.from(selectedCourses),
            total_credits: totalCredits,
            notes,
            updated_at: new Date().toISOString(),
        });
    }

    function restorePlanDraft() {
        if (!selectedStudent) return;
        const draft = readSessionCache(PLAN_DRAFT_KEY);
        if (!draft || String(draft.student_id) !== String(selectedStudent.student_id)) {
            selectedCourses.clear();
            updateSelectedLiveStats();
            renderConsultationPlan();
            return;
        }

        const courses = Array.isArray(draft.courses) ? draft.courses.map(normalizeRecommendedCourse) : [];
        selectedCourses = new Set(draft.selected_course_codes || courses.map(course => course.course_code));
        currentScenario = draft.scenario || 'standard';
        recommendationData = {
            recommended_courses: courses,
            total_recommended_count: courses.length,
            total_recommended_credits: Number(draft.total_credits || 0),
            summary_metrics: { plan_name: draft.scenario_name || 'Kế hoạch tư vấn' },
        };

        const notes = document.getElementById('planConfirmNotes');
        if (notes && !notes.value) notes.value = draft.notes || '';
        const reportNotes = document.getElementById('consultationNotes');
        if (reportNotes && !reportNotes.value) reportNotes.value = draft.notes || '';
        renderConsultationPlan();
        updateSelectedLiveStats();
    }

    function renderConsultationPlan() {
        const body = document.getElementById('consultationPlanBody');
        const tableWrap = document.getElementById('consultationPlanTableWrap');
        const empty = document.getElementById('consultationPlanEmpty');
        if (!body || !tableWrap || !empty) return;

        const courses = getActiveRecommendedCourses();
        if (!courses.length) {
            body.innerHTML = '';
            tableWrap.hidden = true;
            empty.hidden = false;
            return;
        }

        body.innerHTML = [...courses].sort(byCourseCode).map((course, i) => {
            const code = escapeAdvisorHtml(course.course_code || '');
            const name = escapeAdvisorHtml(course.course_name || course.course_code || '');
            const reason = escapeAdvisorHtml(course.reason || 'Đề xuất theo điều kiện học vụ hiện tại');
            const checked = selectedCourses.has(course.course_code) ? 'checked' : '';
            return `
                <tr>
                    <td class="col-stt">${i + 1}</td>
                    <td><input class="course-check" type="checkbox" value="${code}" data-credits="${Number(course.credits || 0)}" ${checked} onchange="AdvisorWorkspace.updateSelectedLiveStats()" aria-label="Chọn ${code}"></td>
                    <td><strong>${code}</strong></td>
                    <td>${name}</td>
                    <td>${Number(course.credits || 0)} TC</td>
                    <td class="text-sm">${reason}</td>
                    <td>
                        <div class="consultation-plan-actions">
                            <button type="button" class="sv-action" onclick="AdvisorWorkspace.editPlanCourseReason('${code}')" title="Sửa lý do" aria-label="Sửa lý do ${code}"><svg xmlns="http://www.w3.org/2000/svg" width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z"/></svg></button>
                            <button type="button" class="sv-action sv-action--danger" onclick="AdvisorWorkspace.removeCourseFromPlan('${code}')" title="Xóa khỏi kế hoạch" aria-label="Xóa ${code} khỏi kế hoạch"><svg xmlns="http://www.w3.org/2000/svg" width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 6h18M8 6V4a1 1 0 0 1 1-1h6a1 1 0 0 1 1 1v2M19 6l-1 14a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1L5 6M10 11v6M14 11v6"/></svg></button>
                        </div>
                    </td>
                </tr>`;
        }).join('');
        empty.hidden = true;
        tableWrap.hidden = false;
    }

    function openAddCourseModal() {
        const plan = getActiveRecommendationPlan();
        if (!selectedStudent || !plan) {
            alert('Hãy chọn sinh viên và chạy gợi ý trước khi thêm học phần.');
            return;
        }
        const inPlan = new Set(getActiveRecommendedCourses().map(course => String(course.course_code || '').toUpperCase()));
        const availableCourses = Array.from(courseMap.values())
            .filter(course => !inPlan.has(String(course.code || '').toUpperCase()))
            .sort((a, b) => String(a.code || '').localeCompare(String(b.code || '')));
        if (!availableCourses.length) {
            alert('Không còn học phần nào trong danh mục để thêm.');
            return;
        }

        const content = document.createElement('div');
        const selectLabel = document.createElement('label');
        selectLabel.textContent = 'Học phần cần bổ sung';
        selectLabel.htmlFor = 'addPlanCourseSelect';
        selectLabel.style.cssText = 'display:block; margin-bottom:8px; font-weight:700; color:#334155;';
        const select = document.createElement('select');
        select.id = 'addPlanCourseSelect';
        select.className = 'form-select';
        select.style.cssText = 'width:100%; margin-bottom:16px;';
        select.innerHTML = availableCourses.map(course =>
            `<option value="${escapeAdvisorHtml(course.code || '')}">${escapeAdvisorHtml(course.code || '')} — ${escapeAdvisorHtml(course.name || course.code || '')} (${Number(course.credits || 0)} TC)</option>`
        ).join('');
        const reasonLabel = document.createElement('label');
        reasonLabel.textContent = 'Lý do bổ sung';
        reasonLabel.htmlFor = 'addPlanCourseReason';
        reasonLabel.style.cssText = 'display:block; margin-bottom:8px; font-weight:700; color:#334155;';
        const reasonInput = document.createElement('textarea');
        reasonInput.id = 'addPlanCourseReason';
        reasonInput.className = 'form-textarea';
        reasonInput.rows = 3;
        reasonInput.maxLength = 500;
        reasonInput.placeholder = 'Ví dụ: Theo nguyện vọng hoặc cần hoàn thành nhóm tự chọn';
        reasonInput.style.width = '100%';
        content.append(selectLabel, select, reasonLabel, reasonInput);

        window.UIComponents?.showModalDialog({
            title: 'Thêm học phần vào kế hoạch',
            description: 'Học phần bổ sung sẽ được lưu vào kế hoạch tư vấn hiện tại.',
            content,
            actions: [
                { label: 'Hủy', variant: 'secondary' },
                { label: 'Xác nhận thêm', onClick: () => addCourseToPlan(select.value, reasonInput.value) },
            ],
        });
    }

    async function addCourseToPlan(courseCode, courseReason = '') {
        const code = String(courseCode || '').trim().toUpperCase();
        const plan = getActiveRecommendationPlan();
        if (!code || !plan) return;
        if (getActiveRecommendedCourses().some(course => course.course_code === code)) return;

        const course = courseMap.get(code);
        if (!course) {
            alert('Không tìm thấy học phần trong danh mục.');
            return;
        }
        const coursesToValidate = [
            ...getActiveRecommendedCourses().filter(item => selectedCourses.has(item.course_code)),
            { course_code: code },
        ];
        const validation = await validateAdvisorPlanCourses(coursesToValidate);
        if (!validation.success) {
            alert(`Không thể thêm học phần: ${validation.error}`);
            return;
        }

        plan.recommended_courses = plan.recommended_courses || [];
        plan.recommended_courses.push({
            course_code: code,
            course_name: course.name || code,
            credits: Number(course.credits || 0),
            course_type: course.course_type || 'Điều chỉnh bởi CVHT',
            reason: String(courseReason || '').trim() || 'Bổ sung thủ công bởi Cố vấn học tập',
            manually_added: true,
        });
        selectedCourses.add(code);
        renderConsultationPlan();
        updateSelectedLiveStats();
    }

    function editPlanCourseReason(courseCode) {
        const course = getActiveRecommendedCourses().find(item => item.course_code === courseCode);
        if (!course) return;

        const content = document.createElement('div');
        const label = document.createElement('label');
        label.htmlFor = 'editPlanCourseReasonInput';
        label.textContent = `Lý do tư vấn cho ${courseCode}`;
        label.style.cssText = 'display:block; margin-bottom:8px; font-weight:700; color:#334155;';
        const input = document.createElement('textarea');
        input.id = 'editPlanCourseReasonInput';
        input.className = 'form-textarea';
        input.rows = 4;
        input.maxLength = 500;
        input.value = course.reason || '';
        input.style.width = '100%';
        content.append(label, input);

        if (!window.UIComponents?.showModalDialog) return;
        window.UIComponents.showModalDialog({
            title: 'Cập nhật lý do tư vấn',
            description: 'Nội dung này sẽ được lưu cùng kế hoạch tư vấn của sinh viên.',
            content,
            actions: [
                { label: 'Hủy', variant: 'secondary' },
                {
                    label: 'Lưu thay đổi',
                    onClick: () => {
                        course.reason = input.value.trim() || 'Điều chỉnh bởi Cố vấn học tập';
                        renderConsultationPlan();
                        updateSelectedLiveStats();
                    },
                },
            ],
        });
        setTimeout(() => input.focus(), 0);
    }

    function removeCourseFromPlan(courseCode) {
        const plan = getActiveRecommendationPlan();
        if (!plan) return;
        const course = getActiveRecommendedCourses().find(item => item.course_code === courseCode);
        if (!course || !window.UIComponents?.showModalDialog) return;

        window.UIComponents.showModalDialog({
            title: 'Xóa học phần khỏi kế hoạch?',
            description: `${courseCode} — ${course.course_name || courseCode} sẽ không còn trong kế hoạch tư vấn hiện tại.`,
            content: 'Bạn vẫn có thể thêm lại học phần này trước khi chốt kế hoạch.',
            actions: [
                { label: 'Hủy', variant: 'secondary' },
                {
                    label: 'Xóa học phần',
                    variant: 'danger',
                    onClick: () => {
                        plan.recommended_courses = getActiveRecommendedCourses()
                            .filter(item => item.course_code !== courseCode);
                        selectedCourses.delete(courseCode);
                        renderConsultationPlan();
                        updateSelectedLiveStats();
                    },
                },
            ],
        });
    }
    let currentRiskFilter = 'ALL';

    function init() {
        document.body.dataset.activeRole = "advisor";
        initStarRatings();
        initRiskFilters();
        initStudentStatusTabs();
        document.getElementById('planConfirmNotes')?.addEventListener('input', savePlanDraft);

        loadCourseCatalog();
        loadAllStudents().then(() => {
            const urlParams = new URLSearchParams(window.location.search);
            const targetId = urlParams.get('id');
            if (targetId) {
                selectStudent(targetId);
            }
        });
        loadCommunityEvaluations();

    }

    // --- 1. Load Stats ---
    async function loadAdvisorStats() {
        const renderStats = (data) => {
            if (!data) return;
            if (document.getElementById('statTotalStudents')) document.getElementById('statTotalStudents').textContent = data.total_students || 0;
            if (document.getElementById('statAtRiskStudents')) document.getElementById('statAtRiskStudents').textContent = data.at_risk_students || 0;
            if (document.getElementById('badgeAtRiskCount')) document.getElementById('badgeAtRiskCount').textContent = data.at_risk_students || 0;
            if (document.getElementById('statConsultations')) document.getElementById('statConsultations').textContent = data.total_consultations || 0;
            if (document.getElementById('statAvgRating')) document.getElementById('statAvgRating').textContent = `${data.average_rating || 5.0} / 5.0`;
        };
        renderStats(readSessionCache(STATS_CACHE_KEY));
        try {
            const res = await fetch('/api/advisor/stats');
            const json = await res.json();
            if (json.success && json.data) {
                writeSessionCache(STATS_CACHE_KEY, json.data);
                renderStats(json.data);
            }
        } catch (err) {
            console.error("Lỗi nạp thống kê CVHT:", err);
        }
    }

    async function loadCourseCatalog() {
        try {
            const res = await fetch('/api/students/courses');
            const json = await res.json();
            if (json.success && Array.isArray(json.data)) {
                json.data.forEach(c => {
                    if (c && c.code) {
                        courseMap.set(String(c.code).trim().toUpperCase(), c);
                    }
                });
            }
        } catch (err) {
            console.error("Lỗi nạp danh mục học phần:", err);
        }
    }

    // --- 2. Load Students & At-Risk Analysis (Chức năng 2 & 6) ---
    async function loadAllStudents() {
        const renderStudents = (data) => {
            studentsList = data;
            populateStandaloneDropdowns();
            renderProfileQuickList();
            renderAtRiskPanel();
            applyFilters();
        };
        const cachedStudents = readSessionCache(STUDENTS_CACHE_KEY) || readPersistentStudentsCache();
        if (Array.isArray(cachedStudents) && cachedStudents.length > 0) {
            renderStudents(cachedStudents);
        }
        try {
            const res = await fetch('/api/students');
            const json = await res.json();
            if (json.success && Array.isArray(json.data)) {
                writeSessionCache(STUDENTS_CACHE_KEY, json.data);
                writePersistentStudentsCache(json.data);
                renderStudents(json.data);
            } else if (!Array.isArray(cachedStudents) || cachedStudents.length === 0) {
                if (document.getElementById('studentsTableBody')) {
                    document.getElementById('studentsTableBody').innerHTML = `<tr><td colspan="9" class="text-center text-red">Lỗi tải danh sách sinh viên: ${json.error || "Không có dữ liệu"}</td></tr>`;
                }
            }
        } catch (err) {
            console.error("Lỗi tải danh sách sinh viên:", err);
            if ((!Array.isArray(cachedStudents) || cachedStudents.length === 0) && document.getElementById('studentsTableBody')) {
                document.getElementById('studentsTableBody').innerHTML = `<tr><td colspan="9" class="text-center text-red">Không thể kết nối máy chủ dữ liệu sinh viên.</td></tr>`;
            }
        }
    }

    function populateStandaloneDropdowns() {
        const optionsHTML = '<option value="">-- Chọn sinh viên từ danh sách --</option>' +
            studentsList.map(s => `<option value="${s.student_id}">${s.student_id} - ${s.name || "SV"} (${s.academic_class || "-"})</option>`).join('');
        
        ['standaloneStudentSelect', 'standaloneScenSelect', 'standaloneRepSelect'].forEach(id => {
            const el = document.getElementById(id);
            if (el) {
                el.innerHTML = optionsHTML;
                if (selectedStudent && selectedStudent.student_id) {
                    el.value = selectedStudent.student_id;
                }
                
                if (window.TomSelect) {
                    if (el.tomselect) {
                        el.tomselect.sync();
                    } else {
                        // Remove conflicting Tailwind form-select class before initializing
                        el.classList.remove('form-select');
                        new TomSelect(el, {
                            create: false,
                            sortField: { field: "text", direction: "asc" },
                            searchField: ['text', 'value'],
                            placeholder: "-- Chọn sinh viên từ danh sách --",
                            maxOptions: null
                        });
                    }
                }
            }
        });
    }

    // Chữ viết tắt lấy theo tên gọi (từ cuối), ví dụ "Nguyễn Văn An" -> "AN".
    function studentInitials(name) {
        return (String(name || '').trim().split(/\s+/).pop() || 'SV').slice(0, 2).toUpperCase();
    }

    // Trang Hồ sơ khi chưa chọn sinh viên: vài sinh viên đầu danh sách để mở nhanh.
    function renderProfileQuickList() {
        const list = document.getElementById('profileQuickList');
        if (!list) return;
        const count = document.getElementById('pfStudentCount');
        if (count) {
            count.textContent = studentsList.length
                ? `${studentsList.length} sinh viên thuộc lớp bạn phụ trách`
                : 'Chưa có sinh viên nào thuộc lớp bạn phụ trách';
        }
        if (!studentsList.length) {
            list.innerHTML = '<p class="pf-quick__none">Bạn chưa được phân công lớp nào, hoặc lớp chưa có sinh viên. Vui lòng liên hệ Phòng Đào tạo.</p>';
            return;
        }
        list.innerHTML = studentsList.slice(0, 8).map(s => `
            <button type="button" class="pf-quick__item" data-student-id="${escapeHtml(s.student_id)}">
                <span class="pf-avatar" aria-hidden="true">${escapeHtml(studentInitials(s.name))}</span>
                <span><strong>${escapeHtml(s.name || 'Chưa cập nhật tên')}</strong><small>${escapeHtml(s.student_id)} · ${escapeHtml(s.academic_class || 'Chưa xếp lớp')}</small></span>
                <span class="pf-quick__gpa">${parseFloat(s.gpa_accumulated || 0).toFixed(2)}<small>GPA</small></span>
            </button>`).join('');
        list.querySelectorAll('[data-student-id]').forEach(btn => {
            btn.addEventListener('click', () => selectStudent(btn.dataset.studentId));
        });
    }

    function initRiskFilters() {
        const selectFilter = document.getElementById('riskStatusFilter');
        if (selectFilter) {
            selectFilter.addEventListener('change', (e) => {
                currentRiskFilter = e.target.value || 'ALL';
                renderAtRiskPanel();
            });
        }

        const riskBtns = document.querySelectorAll('[data-risk-filter]');
        if (riskBtns.length) {
            riskBtns.forEach(btn => {
                btn.addEventListener('click', () => {
                    riskBtns.forEach(b => {
                        b.classList.remove('active');
                        b.style.background = '#f8fafc';
                        b.style.color = '#475569';
                        b.style.borderColor = '#cbd5e1';
                    });
                    btn.classList.add('active');
                    btn.style.background = '#2563eb';
                    btn.style.color = '#ffffff';
                    btn.style.borderColor = '#2563eb';
                    currentRiskFilter = btn.getAttribute('data-risk-filter') || 'ALL';
                    renderAtRiskPanel();
                });
            });
        }
    }

    function renderAtRiskPanel() {
        const container = document.getElementById('atRiskContainer');
        if (!container) return;

        const hasFilterGroup = document.getElementById('riskFilterGroup') !== null;
        const isAtRiskPage = window.location.pathname.includes('/at-risk') || hasFilterGroup;

        const atRiskList = studentsList.filter(s => {
            if (!s.progress_status || s.progress_status === 'UNKNOWN' || s.progress_status === 'ON_TRACK') {
                return false;
            }
            if (!isAtRiskPage) {
                return s.progress_status === 'BEHIND_SCHEDULE';
            }
            if (currentRiskFilter === 'AT_RISK') return s.progress_status === 'AT_RISK';
            if (currentRiskFilter === 'BEHIND_SCHEDULE') return s.progress_status === 'BEHIND_SCHEDULE';
            return s.progress_status === 'AT_RISK' || s.progress_status === 'BEHIND_SCHEDULE';
        });

        if (atRiskList.length === 0) {
            container.innerHTML = `<div class="p-3 bg-green-50 text-green-700 rounded-lg w-100">🎉 Tuyệt vời! Hiện không có sinh viên nào trong danh sách bộ lọc này.</div>`;
            return;
        }

        container.innerHTML = atRiskList.map(s => {
            const gpa = parseFloat(s.gpa_accumulated || 0).toFixed(2);
            const failed = s.failed_courses_count || 0;
            const isBehind = s.progress_status === 'BEHIND_SCHEDULE';
            const riskLabel = isBehind ? 'Chậm tiến độ' : 'Có nguy cơ';
            const badgeBg = isBehind ? '#fee2e2' : '#fef08a';
            const badgeColor = isBehind ? '#991b1b' : '#854d0e';
            const badgeBorder = isBehind ? '#fca5a5' : '#fde047';
            const icon = isBehind ? '🚨' : '⚠️';
            const message = s.progress_message || `Nợ học phần: ${failed} học phần`;
            return `
                <div class="risk-card">
                    <div class="risk-card__top">
                        <div>
                            <div class="risk-card__name">${s.name || "Sinh viên"}</div>
                            <div class="risk-card__id">${s.student_id} • ${s.academic_class || ""}</div>
                        </div>
                        <span class="risk-badge" style="background-color: ${badgeBg}; color: ${badgeColor}; border: 1px solid ${badgeBorder}; padding: 4px 10px; border-radius: 9999px; font-size: 0.75rem; font-weight: 600; display: inline-flex; align-items: center; gap: 4px;">${icon} ${riskLabel}</span>
                    </div>
                    <div class="risk-card__stats">
                        <span>GPA: <strong>${gpa}</strong></span>
                        <span>${message}</span>
                    </div>
                    <a href="/advisor/profile?id=${s.student_id}" class="risk-card__btn" style="text-decoration:none; text-align:center; display:block;">
                        👉 Tư vấn & Gỡ nút thắt ➔
                    </a>
                </div>
            `;
        }).join('');

    }

    const STUDENT_STATUS = {
        normal: { badge: 'normal', label: 'Đúng tiến độ' },
        debt: { badge: 'debt', label: 'Có học phần cần học lại' },
        at_risk: { badge: 'warning', label: 'Có nguy cơ chậm tiến độ' },
        behind: { badge: 'risk', label: 'Chậm tiến độ' },
    };
    let studentStatusFilter = '';

    function studentStatus(s) {
        if (s.progress_status === 'BEHIND_SCHEDULE') return 'behind';
        if (s.progress_status === 'AT_RISK') return 'at_risk';
        const failed = parseInt(s.failed_courses_count || 0);
        // Chưa phân tích được tiến độ: tạm đánh giá theo GPA và số học phần chưa đạt.
        if (s.progress_status !== 'ON_TRACK' && (parseFloat(s.gpa_accumulated || 0) < 2.0 || failed > 1)) return 'at_risk';
        return failed > 0 ? 'debt' : 'normal';
    }

    function initStudentStatusTabs() {
        document.querySelectorAll('[data-status]').forEach(btn => {
            btn.addEventListener('click', () => {
                studentStatusFilter = btn.dataset.status;
                applyFilters();
            });
        });
    }

    function applyFilters() {
        const tbody = document.getElementById('studentsTableBody');
        if (!tbody) return;

        const keyword = (document.getElementById('filterSearch')?.value || "").trim().toLowerCase();
        const matched = studentsList.filter(s => !keyword
            || String(s.student_id).toLowerCase().includes(keyword)
            || (s.name || "").toLowerCase().includes(keyword));
        const filtered = matched.filter(s => !studentStatusFilter || studentStatus(s) === studentStatusFilter);

        document.querySelectorAll('[data-status]').forEach(btn => {
            const status = btn.dataset.status;
            const active = status === studentStatusFilter;
            btn.classList.toggle('active', active);
            btn.setAttribute('aria-pressed', String(active));
            btn.querySelector('span').textContent = status ? matched.filter(s => studentStatus(s) === status).length : matched.length;
        });
        document.getElementById('filterResultCount').textContent = filtered.length;
        document.getElementById('filterTotalCount').textContent = studentsList.length;

        if (filtered.length === 0) {
            tbody.innerHTML = studentsList.length
                ? `<tr><td colspan="9"><strong>Không tìm thấy sinh viên phù hợp</strong><button type="button" class="pf-btn" onclick="AdvisorWorkspace.resetFilters()">Xóa bộ lọc</button></td></tr>`
                : `<tr><td colspan="9"><strong>Chưa có sinh viên nào</strong>Bạn chưa được phân công lớp, hoặc lớp chưa có sinh viên.</td></tr>`;
            return;
        }

        tbody.innerHTML = filtered.map((s, idx) => {
            const gpa = parseFloat(s.gpa_accumulated || 0).toFixed(2);
            const status = STUDENT_STATUS[studentStatus(s)];
            const name = escapeHtml(s.name || "Chưa cập nhật");
            const id = encodeURIComponent(s.student_id);
            return `
                <tr>
                    <td class="col-stt">${idx + 1}</td>
                    <td><strong>${escapeHtml(s.student_id)}</strong></td>
                    <td><a class="sv-name" href="/advisor/profile?id=${id}">${name}</a></td>
                    <td>${escapeHtml(s.academic_class || "-")}</td>
                    <td>${escapeHtml(s.specialization || "Chưa chọn")}</td>
                    <td><strong class="${gpa < 2.0 ? 'text-red' : ''}">${gpa}</strong></td>
                    <td>${s.total_credits_accumulated || 0} TC</td>
                    <td><span class="badge-status ${status.badge}">${status.label}</span></td>
                    <td>
                        <span class="sv-actions">
                            <a href="/advisor/profile?id=${id}" class="sv-action" title="Xem hồ sơ sinh viên" aria-label="Xem hồ sơ ${name}">
                                <svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 12s3-7 10-7 10 7 10 7-3 7-10 7-10-7-10-7Z"/><circle cx="12" cy="12" r="3"/></svg>
                            </a>
                            <a href="/advisor/scenarios?id=${id}" class="sv-action sv-action--plan" title="Sinh kế hoạch học tập" aria-label="Sinh kế hoạch học tập cho ${name}">
                                <svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m12 3-1.912 5.813a2 2 0 0 1-1.275 1.275L3 12l5.813 1.912a2 2 0 0 1 1.275 1.275L12 21l1.912-5.813a2 2 0 0 1 1.275-1.275L21 12l-5.813-1.912a2 2 0 0 1-1.275-1.275L12 3Z"/><path d="M5 3v4"/><path d="M3 5h4"/></svg>
                            </a>
                        </span>
                    </td>
                </tr>
            `;
        }).join('');
    }

    function resetFilters() {
        const search = document.getElementById('filterSearch');
        if (search) search.value = "";
        studentStatusFilter = '';
        applyFilters();
    }

    // --- 3. Student Profile Selection (Chức năng 3) ---
    async function selectStudent(studentId) {
        try {
            if (courseMap.size === 0) {
                await loadCourseCatalog();
            }
            const res = await fetch(`/api/students/${studentId}`);
            const json = await res.json();
            if (json.success && json.data) {
                selectedStudent = json.data;
                updateProfileUI();
                updateScenarioStudentUI();
                if (window.location.pathname.includes('/advisor/consultation') || window.location.pathname.includes('/advisor/reports')) {
                    restorePlanDraft();
                }
                loadConsultationHistory(studentId);
                
                // Sync select boxes across pages
                ['standaloneStudentSelect', 'standaloneScenSelect', 'standaloneRepSelect'].forEach(id => {
                    const el = document.getElementById(id);
                    if (!el) return;
                    // TomSelect không tự cập nhật phần hiển thị khi chỉ gán value cho <select> gốc.
                    if (el.tomselect) el.tomselect.setValue(studentId, true);
                    else el.value = studentId;
                });
            } else {
                alert(`Không thể lấy chi tiết sinh viên ${studentId}: ${json.error}`);
            }
        } catch (err) {
            console.error("Lỗi lấy chi tiết sinh viên:", err);
            alert("Lỗi kết nối khi lấy dữ liệu chi tiết sinh viên.");
        }
    }

    function updateProfileUI() {
        if (!selectedStudent) return;
        if (document.getElementById('profileEmptyState')) document.getElementById('profileEmptyState').style.display = 'none';
        if (document.getElementById('profileBanner')) document.getElementById('profileBanner').style.display = 'flex';
        if (document.getElementById('profileContent')) document.getElementById('profileContent').style.display = 'block';

        const s = selectedStudent;
        if (document.getElementById('profAvatar')) document.getElementById('profAvatar').textContent = studentInitials(s.name);
        if (document.getElementById('profName')) document.getElementById('profName').textContent = s.name || "Chưa cập nhật tên";
        if (document.getElementById('profId')) document.getElementById('profId').textContent = s.student_id;
        if (document.getElementById('profClass')) document.getElementById('profClass').textContent = s.academic_class || "Chưa xếp lớp";
        if (document.getElementById('profMajor')) document.getElementById('profMajor').textContent = s.major || "CNTT";
        if (document.getElementById('profSpec')) document.getElementById('profSpec').textContent = s.specialization || "Chưa chọn";
        if (document.getElementById('profGoal')) document.getElementById('profGoal').textContent = s.study_goal || "Đúng tiến độ";

        const gpa = parseFloat(s.gpa_accumulated || 0).toFixed(2);
        if (document.getElementById('profGpa')) document.getElementById('profGpa').textContent = gpa;
        if (document.getElementById('profCredits')) document.getElementById('profCredits').textContent = `${s.total_credits_accumulated || 0} TC`;
        if (document.getElementById('profSem')) document.getElementById('profSem').textContent = `Học kỳ ${s.current_semester || 1}`;

        let badgeClass = "normal";
        let badgeText = "Đúng tiến độ";
        const failed = (s.failed_courses || []).length;
        const progressStatus = s.progress_analysis?.progress_status;
        if (progressStatus === 'BEHIND_SCHEDULE') {
            badgeClass = "risk"; badgeText = "Chậm tiến độ";
        } else if (progressStatus === 'AT_RISK') {
            badgeClass = "risk"; badgeText = "Nguy cơ chậm tiến độ";
        } else if (failed > 0) {
            badgeClass = "debt"; badgeText = "Có học phần nợ";
        } else if (false) {
            badgeClass = "good"; badgeText = "Khá / Giỏi";
        }
        if (progressStatus === 'BEHIND_SCHEDULE') {
            badgeClass = "risk";
            badgeText = "Sinh viên chậm tiến độ";
        } else if (progressStatus === 'AT_RISK') {
            badgeClass = "warning";
            badgeText = "Sinh viên có nguy cơ chậm tiến độ";
        } else if (failed > 0) {
            badgeClass = "debt";
            badgeText = "Có học phần nợ";
        } else {
            badgeClass = "normal";
            badgeText = "Đúng tiến độ";
        }
        if (document.getElementById('profStatusTag')) document.getElementById('profStatusTag').innerHTML = `<span class="badge-status profile-status ${badgeClass}">${badgeText}</span>`;

        const failedCount = (s.failed_courses || []).length;

        if (document.getElementById('profDebt')) document.getElementById('profDebt').textContent = failedCount;
        document.getElementById('pfDebtStat')?.classList.toggle('has-debt', failedCount > 0);

        renderCourseHistory();
    }

    function getStatusClass(status) {
        if (status === "Đạt") return "status-pass";
        if (status === "Chưa đạt") return "status-fail";
        return "status-exempt";
    }

    // Trình bày và cách tính giống trang "Kết quả học tập" của sinh viên (js/student/history.js).
    function renderCourseHistory() {
        const container = document.getElementById('courseHistoryGroups');
        if (!selectedStudent || !container) return;

        const attempts = (selectedStudent.course_attempts || []).map(a => ({ ...a, code: a.course_code, name: a.course_name }));
        if (!attempts.length) {
            container.innerHTML = `<div class="learning-empty-state"><p>Chưa có lịch sử học phần.</p></div>`;
            return;
        }

        const groups = new Map();
        attempts.forEach(attempt => {
            const actualTerm = Number(attempt.actual_term || 0);
            const semesterTaken = Number(attempt.semester_taken || 0);
            const academicYear = attempt.academic_year || "";
            const key = `${actualTerm}|${semesterTaken}|${academicYear}`;
            if (!groups.has(key)) groups.set(key, { actualTerm, semesterTaken, academicYear, items: [] });
            groups.get(key).items.push(attempt);
        });

        // Số liệu tích lũy ở mỗi học kỳ tính từ kỳ đầu tiên đến hết kỳ đó.
        const attemptsToDate = [];
        const gpaTone = (gpa) => (Number(gpa) >= 5 ? "hx-sum--green" : "hx-sum--red");
        container.innerHTML = [...groups.values()].sort((a, b) => a.actualTerm - b.actualTerm).map(group => {
            attemptsToDate.push(...group.items);
            const cumulative = calculateAcademicMetrics(attemptsToDate);
            const semesterGpa = calculateSemesterGpa(group.items);
            const rows = [...group.items].sort((a, b) =>
                String(a.code || "").localeCompare(String(b.code || ""), undefined, { numeric: true })
                || Number(a.attempt_number || 1) - Number(b.attempt_number || 1)
            ).map((attempt, index) => `
                <tr>
                    <td style="text-align: center;">${index + 1}</td>
                    <td><strong>${escapeHtml(attempt.code)}</strong></td>
                    <td>${escapeHtml(attempt.name)}</td>
                    <td style="text-align: center;">${escapeHtml(String(courseMap.get(attempt.code)?.credits ?? "-"))}</td>
                    <td style="text-align: center;">${escapeHtml(formatGradeDisplay(attempt))}</td>
                    <td style="text-align: center;"><span class="attempt-status-badge ${getStatusClass(attempt.status)}">${escapeHtml(attempt.status)}</span></td>
                </tr>`).join('');

            return `
                <div class="semester-group">
                    <div class="semester-group-header">
                        <span class="hx-sem__title">${escapeHtml(getSemesterLabel(group.semesterTaken))}</span>
                        <span class="hx-sem__year">Năm học ${escapeHtml(group.academicYear || "Chưa cập nhật")}</span>
                        <span class="hx-sem__count">${group.items.length} học phần</span>
                    </div>
                    <div class="learning-attempt-table">
                        <table data-pagination="off">
                            <thead>
                                <tr>
                                    <th style="text-align: center; width: 56px;">STT</th>
                                    <th>Mã học phần</th>
                                    <th>Tên học phần</th>
                                    <th style="text-align: center;">TC</th>
                                    <th style="text-align: center;">Điểm</th>
                                    <th style="text-align: center;">Trạng thái</th>
                                </tr>
                            </thead>
                            <tbody>${rows}</tbody>
                        </table>
                    </div>
                    <div class="semester-group-footer">
                        <div class="hx-sum hx-sum--blue"><span>Tổng số tín chỉ học kỳ</span><strong>${calculateSemesterCredits(group.items)}</strong></div>
                        <div class="hx-sum hx-sum--blue"><span>Tổng số tín chỉ tích lũy</span><strong>${cumulative.totalCredits}</strong></div>
                        <div class="hx-sum ${gpaTone(semesterGpa)}"><span>Điểm trung bình học kỳ hệ 10</span><strong>${semesterGpa}</strong></div>
                        <div class="hx-sum ${gpaTone(cumulative.gpa)}"><span>Điểm trung bình tích lũy hệ 10</span><strong>${cumulative.gpa}</strong></div>
                    </div>
                </div>`;
        }).join('');
    }

    // --- 4. Scenarios & Recommendation Engine (Chức năng 4, 5, 8) ---
    function updateScenarioStudentUI() {
        if (!selectedStudent) return;
        if (document.getElementById('repStudentName')) document.getElementById('repStudentName').textContent = selectedStudent.name || "Chưa cập nhật";
        if (document.getElementById('repStudentId')) document.getElementById('repStudentId').textContent = selectedStudent.student_id;

    }

    function normalizeRecommendedCourse(course) {
        const item = course || {};
        const code = item.course_code || item.code || '';
        const name = item.course_name || item.name || code;
        const reason = item.reason || (Array.isArray(item.reasons) ? item.reasons.join('; ') : '');
        return { ...item, course_code: code, course_name: name, reason };
    }

    function updateSelectedLiveStats() {
        let count = 0;
        let credits = 0;
        const checkboxes = document.querySelectorAll('.course-check');
        if (checkboxes.length > 0) {
            selectedCourses.clear();
            document.querySelectorAll('.course-check:checked').forEach(chk => {
                count++;
                credits += parseInt(chk.dataset.credits || 0);
                selectedCourses.add(chk.value);
            });
        } else {
            const selected = getActiveRecommendedCourses()
                .filter(course => selectedCourses.has(course.course_code));
            count = selected.length;
            credits = selected.reduce((sum, course) => sum + Number(course.credits || 0), 0);
        }
        if (document.getElementById('liveSelectedCount')) document.getElementById('liveSelectedCount').textContent = count;
        if (document.getElementById('liveSelectedCredits')) document.getElementById('liveSelectedCredits').textContent = credits;
        savePlanDraft();
    }

    // Trang Sinh kế hoạch: lưu phương án đang chọn làm bản nháp rồi sang trang chốt kế hoạch.
    function startConsultation(studentId, studentName, plan) {
        const courses = (plan?.recommended_courses || []).map(normalizeRecommendedCourse);
        if (!studentId || !courses.length) return;
        writeSessionCache(PLAN_DRAFT_KEY, {
            student_id: studentId,
            student_name: studentName || '',
            scenario: 'standard',
            scenario_name: plan.plan_label || 'Kế hoạch đề xuất',
            courses: courses.map(course => ({ ...course, reason: course.reason_text || course.reason })),
            selected_course_codes: courses.map(course => course.course_code),
            total_credits: courses.reduce((sum, course) => sum + Number(course.credits || 0), 0),
            notes: '',
            updated_at: new Date().toISOString(),
        });
        window.location.href = `/advisor/consultation?id=${encodeURIComponent(studentId)}`;
    }

    function goToScenarios() {
        const id = selectedStudent?.student_id;
        window.location.href = id
            ? `/advisor/scenarios?id=${encodeURIComponent(id)}`
            : '/advisor/scenarios';
    }

    function goToReports() {
        if (!selectedStudent) {
            alert('Vui lòng chọn sinh viên trước khi xuất báo cáo.');
            return;
        }
        savePlanDraft();
        exportPrintReport();
    }

    // --- 5. Prerequisite Chain Modal (Chức năng 5) ---
    function escapeAdvisorHtml(value) {
        return String(value ?? '').replace(/[&<>'"]/g, char => ({
            '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;'
        }[char]));
    }

    // --- 6. Plan Confirmation & Consultation Saving (Chức năng 7 & 8) ---
    async function confirmPlan() {
        if (!selectedStudent) {
            alert("Chưa có sinh viên nào được chọn.");
            return;
        }
        if (selectedCourses.size === 0) {
            if (!confirm("Bạn chưa chọn học phần nào cho kế hoạch này. Bạn có chắc muốn chốt kế hoạch rỗng?")) return;
        }

        const notes = (document.getElementById('planConfirmNotes')?.value || "").trim();
        const courses = getActiveRecommendedCourses().filter(course => selectedCourses.has(course.course_code));
        const validation = await validateAdvisorPlanCourses(courses);
        if (!validation.success) {
            alert(`Không thể chốt kế hoạch: ${validation.error}`);
            return;
        }
        const totalCred = Number(validation.data?.total_credits || 0);

        const payload = {
            student_id: selectedStudent.student_id,
            student_name: selectedStudent.name || "",
            notes: notes || "Xác nhận kế hoạch học tập theo gợi ý của Cố vấn học tập.",
            recommended_courses: courses,
            scenario_used: getActiveRecommendationPlan()?.summary_metrics?.plan_name || currentScenario,
            total_credits: totalCred
        };

        try {
            const res = await fetch('/api/advisor/consultations', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload)
            });
            const json = await res.json();
            if (json.success) {
                if (document.getElementById('consultationNotes')) {
                    document.getElementById('consultationNotes').value = notes;
                }
                loadConsultationHistory(selectedStudent.student_id);
                window.UIComponents?.showModalDialog({
                    title: 'Đã xác nhận kế hoạch tư vấn',
                    description: `Kế hoạch của ${selectedStudent.name || selectedStudent.student_id} đã được lưu thành công.`,
                    content: `Đã chốt ${selectedCourses.size} học phần, tổng ${totalCred} tín chỉ. Bạn có thể xuất phiếu tư vấn ngay hoặc ở lại để tiếp tục rà soát.`,
                    actions: [
                        { label: 'Ở lại trang này', variant: 'secondary' },
                        { label: 'Xuất báo cáo tư vấn', onClick: goToReports },
                    ],
                });
            } else {
                alert(`Lỗi khi lưu kế hoạch: ${json.error}`);
            }
        } catch (err) {
            console.error("Lỗi lưu kế hoạch:", err);
            alert("Lỗi kết nối khi gửi dữ liệu xác nhận kế hoạch.");
        }
    }

    async function saveConsultationNote() {
        if (!selectedStudent) {
            alert("Vui lòng chọn sinh viên cần ghi nhận tư vấn.");
            return;
        }
        const notes = (document.getElementById('consultationNotes')?.value || "").trim();
        if (!notes) {
            alert("Vui lòng nhập nội dung nhận xét tư vấn trước khi lưu.");
            return;
        }

        const payload = {
            student_id: selectedStudent.student_id,
            student_name: selectedStudent.name || "",
            notes: notes,
            recommended_courses: getActiveRecommendedCourses().filter(course => selectedCourses.has(course.course_code)),
            scenario_used: "Ghi nhận tư vấn tự do",
            total_credits: parseInt(document.getElementById('liveSelectedCredits')?.textContent || 0)
        };

        try {
            const res = await fetch('/api/advisor/consultations', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload)
            });
            const json = await res.json();
            if (json.success) {
                alert("💾 Đã lưu hồ sơ nhận xét tư vấn thành công.");
                document.getElementById('consultationNotes').value = "";
                loadConsultationHistory(selectedStudent.student_id);
            } else {
                alert(`Lỗi lưu nhận xét: ${json.error}`);
            }
        } catch (err) {
            console.error("Lỗi lưu nhận xét:", err);
            alert("Lỗi kết nối khi lưu nhận xét tư vấn.");
        }
    }

    async function loadConsultationHistory(studentId) {
        const container = document.getElementById('historyListContainer');
        if (!container) return;

        try {
            const res = await fetch(`/api/advisor/consultations/${studentId}`);
            const json = await res.json();
            if (json.success && Array.isArray(json.data) && json.data.length > 0) {
                container.innerHTML = json.data.map(item => `
                    <div class="history-item">
                        <div class="history-item__top">
                            <span>📌 ${item.scenario_used || "Tư vấn KHHT"} (${item.total_credits || 0} TC)</span>
                            <small class="text-gray">${item.created_at || ""}</small>
                        </div>
                        <div class="text-sm text-gray">CVHT: <strong>${item.advisor_name || "Hệ thống"}</strong></div>
                        <div class="history-item__notes">${item.notes || "Không có ghi chú thêm."}</div>
                    </div>
                `).join('');
            } else {
                container.innerHTML = `<p class="text-gray text-sm">Chưa có bản ghi tư vấn nào cho sinh viên này.</p>`;
            }
        } catch (err) {
            console.error("Lỗi tải lịch sử tư vấn:", err);
        }
    }

    function getOrCreatePrintContainer() {
        let container = document.getElementById('printReportContainer');
        if (!container) {
            container = document.createElement('div');
            container.id = 'printReportContainer';
            container.className = 'print-only';
            document.body.appendChild(container);
        }
        return container;
    }

    // --- In Hồ sơ / In Kế hoạch học tập (Tham khảo UI sinh viên) ---
    function getSemesterLabel(semesterTaken) {
        const semester = Number(semesterTaken);
        if (semester === 1) return "Học kỳ 1";
        if (semester === 2) return "Học kỳ 2";
        if (semester === 3) return "Học kỳ 3";
        return "Chưa xác định";
    }

    // Cờ "Không tính vào điểm trung bình tích lũy" do Phòng Đào tạo đặt ở Quản lý học phần (server cấp theo danh mục).
    function isNonAccumulatedCourse(code) {
        return Boolean(courseMap.get(String(code || '').trim().toUpperCase())?.excluded_from_accumulation);
    }

    function formatGradeDisplay(attempt) {
        if (attempt.status === "Không tính điểm" || attempt.status === "Miễn") {
            return attempt.status;
        }
        if (attempt.status === "Đạt" && (attempt.grade === 0 || attempt.grade === 0.0 || attempt.grade === "0" || attempt.grade === "0.0" || attempt.grade_specified === false || attempt.grade === undefined || attempt.grade === null)) {
            return "Điểm đạt";
        }
        if (attempt.grade !== undefined && attempt.grade !== null && attempt.grade !== "") {
            const num = Number(attempt.grade);
            return isNaN(num) ? "0.0" : num.toFixed(1);
        }
        return attempt.status || "-";
    }

    function calculateAcademicMetrics(attempts) {
        const courseSummaryMap = {};
        
        attempts.forEach(attempt => {
            const key = attempt.code || attempt.course_code;
            if (!key) return;
            
            if (!courseSummaryMap[key]) {
                const courseInfo = courseMap.get(key);
                courseSummaryMap[key] = {
                    code: key,
                    name: attempt.name || attempt.course_name,
                    hasPassed: false,
                    bestGrade: null,
                    credits: courseInfo ? Number(courseInfo.credits || 0) : 0,
                    gradeSpecified: false
                };
            }
            
            const entry = courseSummaryMap[key];
            const isPassed = ["Đạt", "Miễn", "Không tính điểm"].includes(attempt.status);
            
            if (isPassed) {
                entry.hasPassed = true;
                if (attempt.grade_specified && attempt.status === "Đạt") {
                    const g = parseFloat(attempt.grade);
                    if (!isNaN(g) && (entry.bestGrade === null || g > entry.bestGrade)) {
                        entry.bestGrade = g;
                        entry.gradeSpecified = true;
                    }
                }
            }
        });

        const uniqueCourses = Object.values(courseSummaryMap);
        const passedCourses = uniqueCourses.filter(c => c.hasPassed);
        
        const accumulatedCredits = passedCourses.reduce((sum, c) => {
            if (isNonAccumulatedCourse(c.code)) return sum;
            return sum + (c.credits || 0);
        }, 0) + window.EnglishLevels.creditedCredits(passedCourses.map(c => c.code),
            code => courseMap.get(code)?.credits, isNonAccumulatedCourse);

        let totalGradePoints = 0;
        let totalCreditsForGpa = 0;
        
        passedCourses.forEach(c => {
            if (isNonAccumulatedCourse(c.code)) return;
            
            if (c.gradeSpecified && c.bestGrade !== null) {
                const credits = c.credits || 0;
                if (credits > 0) {
                    totalGradePoints += c.bestGrade * credits;
                    totalCreditsForGpa += credits;
                }
            }
        });

        const gpa = totalCreditsForGpa > 0 ? (totalGradePoints / totalCreditsForGpa).toFixed(2) : "0.00";
        return { totalCredits: accumulatedCredits, gpa };
    }

    // Điểm TB học kỳ (khác điểm TB tích lũy): tính mọi lần học có điểm số trong kỳ,
    // kể cả học phần chưa đạt; vẫn loại học phần Miễn/Không tính điểm/Điểm đạt (không có điểm số)
    // và các học phần được đánh dấu không tính tích lũy.
    function calculateSemesterGpa(attempts) {
        let totalGradePoints = 0;
        let totalCredits = 0;
        attempts.forEach(attempt => {
            if (!attempt.code || !attempt.grade_specified) return;
            if (["Miễn", "Không tính điểm"].includes(attempt.status)) return;
            if (isNonAccumulatedCourse(attempt.code)) return;
            const grade = parseFloat(attempt.grade);
            const credits = Number(courseMap.get(attempt.code)?.credits || 0);
            if (isNaN(grade) || credits <= 0) return;
            totalGradePoints += grade * credits;
            totalCredits += credits;
        });
        return totalCredits > 0 ? (totalGradePoints / totalCredits).toFixed(2) : "0.00";
    }

    // Tổng tín chỉ của mọi học phần trong kỳ (cột TC), kể cả học phần chưa đạt, miễn và không tính tích lũy.
    function calculateSemesterCredits(attempts) {
        const codes = new Set(attempts.map((attempt) => attempt.code).filter(Boolean));
        return [...codes].reduce((sum, code) => sum + Number(courseMap.get(code)?.credits || 0), 0);
    }

    function printStudentProfile() {
        if (!selectedStudent) {
            alert("Vui lòng chọn một sinh viên để in hồ sơ học tập.");
            return;
        }
        
        const s = selectedStudent;
        const attempts = (s.course_attempts || []).map(a => ({
            ...a,
            code: a.course_code,
            name: a.course_name
        }));
        
        const metrics = calculateAcademicMetrics(attempts);
        const container = getOrCreatePrintContainer();
        
        const studentName = s.name || "";
        const major = s.major || "";
        const academicClass = s.academic_class || "";
        const studentIdToDisplay = s.student_id || "";
        const yearAdmitted = s.year_admitted || "";
        
        const groups = new Map();
        attempts.forEach(attempt => {
            const actualTerm = Number(attempt.actual_term || 0);
            const semesterTaken = Number(attempt.semester_taken || 0);
            const academicYear = attempt.academic_year || "";
            const groupKey = `${actualTerm}|${semesterTaken}|${academicYear}`;
            if (!groups.has(groupKey)) {
                groups.set(groupKey, {
                    semesterTaken,
                    academicYear,
                    actualTerm,
                    items: []
                });
            }
            groups.get(groupKey).items.push(attempt);
        });
        const sortedGroups = Array.from(groups.values()).sort((a, b) => {
            return (Number(a.actualTerm) || 0) - (Number(b.actualTerm) || 0);
        });

        let tableHtml = `
            <table class="print-table print-table--transcript">
                <thead>
                    <tr>
                        <th>STT</th>
                        <th>Mã HP</th>
                        <th>Tên học phần</th>
                        <th>TC</th>
                        <th>Kết quả</th>
                    </tr>
                </thead>
                <tbody>
        `;

        const attemptsSoFar = [];
        sortedGroups.forEach(group => {
            const groupMetrics = calculateAcademicMetrics(group.items);
            attemptsSoFar.push(...group.items);
            const cumulativeMetrics = calculateAcademicMetrics(attemptsSoFar);
            const semesterGpa = calculateSemesterGpa(group.items);
            tableHtml += `
                <tr class="print-group-header">
                    <td colspan="5" style="text-align: left;">${getSemesterLabel(group.semesterTaken)} năm học ${group.academicYear || "-"}</td>
                </tr>
            `;
            
            group.items
                .sort((a, b) => {
                    const codeDiff = String(a.code || "").localeCompare(String(b.code || ""), undefined, { numeric: true });
                    if (codeDiff !== 0) return codeDiff;
                    return Number(a.attempt_number || 1) - Number(b.attempt_number || 1);
                })
                .forEach((attempt, index) => {
                    const courseInfo = courseMap.get(attempt.code);
                    const credits = courseInfo ? courseInfo.credits : "";
                    const gradeToDisplay = formatGradeDisplay(attempt);
                    
                    tableHtml += `
                        <tr>
                            <td class="text-center">${index + 1}</td>
                            <td class="text-center">${escapeHtml(attempt.code)}</td>
                            <td>${escapeHtml(attempt.name)}</td>
                            <td class="text-center">${escapeHtml(String(credits))}</td>
                            <td class="text-center">${escapeHtml(gradeToDisplay)}</td>
                        </tr>
                    `;
                });
                
            tableHtml += `
                <tr class="print-group-footer">
                    <td colspan="3"><strong>Số tín chỉ đạt trong học kỳ:</strong></td>
                    <td colspan="2" class="text-center"><strong>${groupMetrics.totalCredits}</strong></td>
                </tr>
                <tr class="print-group-footer">
                    <td colspan="3"><strong>ĐVHT TL/ĐTB TL cộng/ĐTB HK:</strong></td>
                    <td colspan="2" class="text-center"><strong>${cumulativeMetrics.totalCredits} | ${cumulativeMetrics.gpa} | ${semesterGpa}</strong></td>
                </tr>
            `;
        });
        
        const today = new Date();
        const dateString = `Khánh Hòa, ngày ${today.getDate().toString().padStart(2, '0')} tháng ${(today.getMonth() + 1).toString().padStart(2, '0')} năm ${today.getFullYear()}`;
        
        tableHtml += `
            </tbody>
            </table>
            
            <div class="print-signature">
                <div class="print-signature-box">
                    <div><i>${dateString}</i></div>
                    <div class="print-sig-title">TL.HIỆU TRƯỞNG</div>
                    <div class="print-sig-title">TRƯỞNG PHÒNG ĐÀO TẠO</div>
                </div>
            </div>
        `;
        
        window.TranscriptPrint.render(container, `
                <div class="print-header">
                    <div class="print-header-left">
                        <div class="print-university">TRƯỜNG ĐẠI HỌC NHA TRANG</div>
                        <div class="print-department">PHÒNG ĐÀO TẠO ĐẠI HỌC</div>
                    </div>
                    <div class="print-header-right">
                        <div class="print-title">BẢNG ĐIỂM HỌC KỲ</div>
                    </div>
                </div>
                
                <div class="print-student-info">
                    <div class="print-info-row">
                        Họ tên: <strong>${escapeHtml(studentName)} - ${escapeHtml(academicClass)} - ${escapeHtml(studentIdToDisplay)}</strong>
                    </div>
                    <div class="print-info-row">
                        Ngành: <strong>Đại học chính quy - ${escapeHtml(major)}</strong>
                    </div>
                    <div class="print-info-row">
                        Điểm TB tích lũy: <strong>${metrics.gpa}</strong> ĐVHT Tích lũy(TC): <strong>${metrics.totalCredits}</strong>
                    </div>
                </div>
                
                ${tableHtml}
        `);
        window.print();
    }

    // --- 7. Export Printable Report (Chức năng 9) ---
    function exportPrintReport() {
        if (!selectedStudent) {
            alert("Vui lòng chọn một sinh viên để xuất báo cáo tư vấn.");
            return;
        }

        const container = getOrCreatePrintContainer();

        const s = selectedStudent;
        const gpa = parseFloat(s.gpa_accumulated || 0).toFixed(2);
        const dateStr = new Date().toLocaleDateString('vi-VN', { day: '2-digit', month: '2-digit', year: 'numeric' });
        const notes = (document.getElementById('consultationNotes')?.value || "").trim() || "Xác nhận kế hoạch học tập theo gợi ý từ thuật toán ontology.";

        let coursesRows = "";
        if (selectedCourses.size > 0 && recommendationData) {
            let list = [];
            if (Array.isArray(recommendationData.plans)) {
                list = recommendationData.plans[currentCompareIndex]?.recommended_courses || [];
            } else {
                list = recommendationData.recommended_courses || [];
            }
            list.filter(c => selectedCourses.has(c.course_code)).sort(byCourseCode).forEach((c, i) => {
                coursesRows += `
                    <tr>
                        <td>${i + 1}</td>
                        <td><strong>${c.course_code}</strong></td>
                        <td>${c.course_name || c.course_code}</td>
                        <td>${c.credits || 0}</td>
                        <td>${c.reason || "-"}</td>
                    </tr>
                `;
            });
        } else {
            coursesRows = `<tr><td colspan="5" style="text-align: center;">Chưa chọn học phần nào trong kế hoạch</td></tr>`;
        }

        container.innerHTML = `
            <div class="print-header">
                <h2 style="margin: 0;">BỘ GIÁO DỤC VÀ ĐÀO TẠO • TRƯỜNG ĐẠI HỌC NHA TRANG</h2>
                <h1 style="margin: 10px 0 5px; font-size: 20px;">PHIẾU TƯ VẤN & XÁC NHẬN KẾ HOẠCH HỌC TẬP</h1>
                <p style="margin: 0; font-style: italic;">Ngày lập phiếu: ${dateStr}</p>
            </div>

            <div style="margin-top: 20px; line-height: 1.6;">
                <p><strong>Mã sinh viên:</strong> ${s.student_id} &nbsp;&nbsp;&nbsp;&nbsp; <strong>Họ và tên:</strong> ${s.name || "-"}</p>
                <p><strong>Lớp hành chính:</strong> ${s.academic_class || "-"} &nbsp;&nbsp;&nbsp;&nbsp; <strong>Chuyên ngành:</strong> ${s.specialization || "Chưa chọn"}</p>
                <p><strong>Điểm TB tích lũy (GPA):</strong> ${gpa} &nbsp;&nbsp;&nbsp;&nbsp; <strong>Tín chỉ tích lũy:</strong> ${s.total_credits_accumulated || 0} TC</p>
                <p><strong>Cố vấn học tập phụ trách:</strong> ${sessionStorage.getItem("advisorName") || "Trần Thị A"}</p>
            </div>

            <h3 style="margin: 25px 0 10px; font-size: 16px;">1. DANH SÁCH HỌC PHẦN ĐƯỢC THỐNG NHẤT TƯ VẤN</h3>
            <table class="print-table">
                <thead>
                    <tr style="background: #f0f0f0;">
                        <th width="40">STT</th>
                        <th width="100">Mã học phần</th>
                        <th>Tên học phần</th>
                        <th width="70">Tín chỉ</th>
                        <th>Ghi chú / Lý do</th>
                    </tr>
                </thead>
                <tbody>
                    ${coursesRows}
                </tbody>
            </table>

            <h3 style="margin: 25px 0 10px; font-size: 16px;">2. NHẬN XÉT VÀ ĐỊNH HƯỚNG CỦA CỐ VẤN HỌC TẬP</h3>
            <div style="border: 1px solid #000; padding: 15px; min-height: 80px; border-radius: 4px;">
                ${notes}
            </div>

            <div class="print-signatures">
                <div style="text-align: center;">
                    <p><strong>SINH VIÊN</strong></p>
                    <p style="font-style: italic; font-size: 13px;">(Ký và ghi rõ họ tên)</p>
                    <br><br><br>
                    <p>${s.name || "-"}</p>
                </div>
                <div style="text-align: center;">
                    <p><strong>CỐ VẤN HỌC TẬP</strong></p>
                    <p style="font-style: italic; font-size: 13px;">(Ký và ghi rõ họ tên)</p>
                    <br><br><br>
                    <p>${document.querySelector('.workspace-hero strong')?.textContent || "Cố vấn học tập"}</p>
                </div>
            </div>
        `;

        window.print();
    }

    // --- 8. System Evaluations (Chức năng 9) ---
    function initStarRatings() {
        ['ratingAccuracy', 'ratingUsefulness'].forEach(id => {
            const container = document.getElementById(id);
            if (!container) return;
            const stars = container.querySelectorAll('.star');
            stars.forEach(s => {
                s.addEventListener('click', () => {
                    const val = parseInt(s.dataset.val);
                    stars.forEach(st => {
                        st.classList.toggle('active', parseInt(st.dataset.val) <= val);
                    });
                });
            });
        });
    }

    function getRatingValue(id) {
        const container = document.getElementById(id);
        if (!container) return 5;
        const activeStars = container.querySelectorAll('.star.active');
        return activeStars.length || 5;
    }

    async function submitEvaluation() {
        const acc = getRatingValue('ratingAccuracy');
        const use = getRatingValue('ratingUsefulness');
        const comm = (document.getElementById('evalComments')?.value || "").trim();

        const payload = {
            accuracy_rating: acc,
            usefulness_rating: use,
            comments: comm
        };

        try {
            const res = await fetch('/api/advisor/evaluations', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload)
            });
            const json = await res.json();
            if (json.success) {
                if (document.getElementById('evalComments')) document.getElementById('evalComments').value = "";
                loadCommunityEvaluations();
                window.UIComponents?.showModalDialog({
                    title: 'Cảm ơn đánh giá của bạn',
                    description: json.message || 'Đánh giá về hệ thống đã được ghi nhận thành công.',
                    content: `Tính chính xác: ${acc}/5 sao · Tính hữu ích: ${use}/5 sao`,
                    actions: [{ label: 'Đóng', variant: 'secondary' }],
                });
            } else {
                alert(`Lỗi gửi đánh giá: ${json.error}`);
            }
        } catch (err) {
            console.error("Lỗi gửi đánh giá:", err);
            alert("Lỗi kết nối khi gửi đánh giá hệ thống.");
        }
    }

    async function loadCommunityEvaluations() {
        const container = document.getElementById('evalListContainer');
        if (!container) return;

        try {
            const res = await fetch('/api/advisor/evaluations');
            const json = await res.json();
            if (json.success && Array.isArray(json.data) && json.data.length > 0) {
                container.innerHTML = json.data.slice(0, 5).map(item => `
                    <div class="eval-item">
                        <div class="eval-item__top">
                            <span>⭐ Chính xác: ${item.accuracy_rating}/5 | Hữu ích: ${item.usefulness_rating}/5</span>
                            <small class="text-gray">${item.created_at || ""}</small>
                        </div>
                        <div class="text-sm text-gray">Giảng viên: <strong>${item.advisor_name || "CVHT"}</strong></div>
                        ${item.comments ? `<div class="eval-item__comment">${item.comments}</div>` : ''}
                    </div>
                `).join('');
            } else {
                container.innerHTML = `<p class="text-gray text-sm">Chưa có ý kiến phản hồi nào được ghi nhận.</p>`;
            }
        } catch (err) {
            console.error("Lỗi tải đánh giá cộng đồng:", err);
        }
    }

    // --- 10. Add / Update Student Profile (Redirects to standalone editor page) ---
    function openAddStudentModal(targetId = "") {
        if (targetId && typeof targetId === 'string') {
            window.location.href = `/advisor/student-editor?id=${encodeURIComponent(targetId)}`;
        } else {
            window.location.href = `/advisor/student-editor`;
        }
    }

    // Public API
    return {
        init,
        applyFilters,
        resetFilters,
        selectStudent,
        startConsultation,
        goToScenarios,
        goToReports,
        openAddCourseModal,
        addCourseToPlan,
        editPlanCourseReason,
        removeCourseFromPlan,
        updateSelectedLiveStats,
        confirmPlan,
        saveConsultationNote,
        exportPrintReport,
        printStudentProfile,
        submitEvaluation,
        openAddStudentModal
    };
})();

document.addEventListener("DOMContentLoaded", () => {
    AdvisorWorkspace.init();
});
