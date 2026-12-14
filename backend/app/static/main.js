/**
 * JavaScript chính cho hệ thống gợi ý kế hoạch học tập
 * Logic phía giao diện người dùng.
 */

// ========== BIẾN TOÀN CỤC ==========
let allStudents = [];
let selectedStudent = null;
let currentRecommendation = null;

// ========== KHỞI TẠO ==========
document.addEventListener('DOMContentLoaded', function () {
    console.log('Đang khởi tạo trang...');
    // Nếu trang đã có logic load sinh viên riêng (như students.html) thì không chạy load chung ở đây
    if (document.getElementById('studentSelect') && typeof window.currentStudent === 'undefined') {
        loadAllStudents();
    }
    initNavbarScroll();
    initNavbarActiveLink();
    initFlashToasts();

    const urlParams = new URLSearchParams(window.location.search);
    if (urlParams.get('login') === 'success') {
        showToast('Đăng nhập thành công!', 'success', 3000);
        window.history.replaceState({}, document.title, window.location.pathname);
    }

    // Ngăn thay đổi giá trị khi cuộn chuột trên các ô nhập số
    document.addEventListener('wheel', function(event) {
        if (document.activeElement.type === 'number') {
            document.activeElement.blur();
        }
    });
});

// ========== MENU LINK ACTIVE STATE ==========
function initNavbarActiveLink() {
    const currentPath = window.location.pathname;
    document.querySelectorAll('.nav-links a').forEach(link => {
        const href = link.getAttribute('href');
        if (href === currentPath || (href !== '/' && currentPath.startsWith(href))) {
            link.classList.add('active');
        }
    });
}

// ========== HIỆU ỨNG CUỘN NAVBAR ==========
function initNavbarScroll() {
    const navbar = document.querySelector('.navbar');
    if (navbar) {
        window.addEventListener('scroll', () => {
            // Thêm class 'scrolled' khi người dùng cuộn trang
            if (window.scrollY > 20) {
                navbar.classList.add('scrolled');
            } else {
                navbar.classList.remove('scrolled');
            }
        });
    }
}

// ========== BƯỚC 1: TẢI DANH SÁCH SINH VIÊN ==========
async function loadAllStudents() {
    try {
        const response = await fetch('/api/students');
        const data = await response.json();

        if (data.success) {
            allStudents = data.data;
            console.log(`Đã nạp ${allStudents.length} sinh viên`);

            // Đổ dữ liệu vào ô chọn
            populateStudentSelect();
        } else {
            console.error('Lỗi khi nạp danh sách sinh viên:', data.error);
            showError('Không thể tải danh sách sinh viên');
        }
    } catch (error) {
        console.error('Lỗi khi gọi dữ liệu:', error);
        showError('Lỗi kết nối đến server');
    }
}

function populateStudentSelect() {
    const select = document.getElementById('studentSelect');
    if (!select) {
        return;
    }

    select.innerHTML = '<option value="">-- Chọn sinh viên --</option>';

    allStudents.forEach(student => {
        const option = document.createElement('option');
        option.value = student.student_id;
        option.text = `${student.student_id} - ${student.name}`;
        select.appendChild(option);
    });
}

// ========== BƯỚC 1: TÌM SINH VIÊN ==========
function searchStudent() {
    const searchInput = document.getElementById('studentSearch');
    const searchTerm = searchInput.value.trim().toUpperCase();

    if (!searchTerm) {
        showError('Vui lòng nhập mã sinh viên', 'warning');
        return;
    }

    // Tìm sinh viên
    const student = allStudents.find(s => s.student_id.toUpperCase() === searchTerm);
    if (student) {
        document.getElementById('studentSelect').value = student.student_id;
        onStudentSelected();
    } else {
        showError(`Không tìm thấy sinh viên: ${searchTerm}`);
    }
}

// ========== BƯỚC 2: CHỌN SINH VIÊN ==========
async function onStudentSelected() {
    const select = document.getElementById('studentSelect');
    const studentId = select.value;

    if (!studentId) {
        // Ẩn thông tin nếu chưa chọn sinh viên
        document.getElementById('studentProfileSection').style.display = 'none';
        document.getElementById('recommendationActionSection').style.display = 'none';
        document.getElementById('resultsSection').style.display = 'none';

        const eligibleSection = document.getElementById('eligibleCoursesSection');
        if (eligibleSection) {
            eligibleSection.style.display = 'none';
        }
        return;
    }

    try {
        // Lấy hồ sơ chi tiết sinh viên
        const response = await fetch(`/api/students/${studentId}`);
        const data = await response.json();

        if (data.success) {
            selectedStudent = data.data;
            displayStudentProfile(selectedStudent);

            // Hiển thị thông tin và nút thao tác
            document.getElementById('studentProfileSection').style.display = 'block';
            document.getElementById('recommendationActionSection').style.display = 'block';
            document.getElementById('resultsSection').style.display = 'none';

            const eligibleSection = document.getElementById('eligibleCoursesSection');
            if (eligibleSection) {
                eligibleSection.style.display = 'none';
            }

            // Tải tự động danh sách học phần đủ điều kiện học
            fetchEligibleCourses(studentId);
        } else {
            showError('Không thể tải thông tin sinh viên');
        }
    } catch (error) {
        console.error('Lỗi khi gọi dữ liệu:', error);
        showError('Lỗi tải thông tin sinh viên');
    }
}

// ========== BƯỚC 2: HIỂN THỊ HỒ SƠ SINH VIÊN ==========
function displayStudentProfile(student) {
    document.getElementById('profileStudentId').textContent = student.student_id;
    document.getElementById('profileName').textContent = student.name;
    document.getElementById('profileMajor').textContent = student.major || '-';
    document.getElementById('profileSpecialization').textContent = student.specialization || 'Chưa chọn';
    document.getElementById('profileGoal').textContent = translateStudyGoal(student.study_goal);
    document.getElementById('profileSemester').textContent = student.current_semester;
    document.getElementById('profileCredits').textContent = student.total_credits_accumulated;
    const gpaEl = document.getElementById('profileGPA');
    if (gpaEl) {
        gpaEl.textContent = student.gpa_accumulated !== undefined ? Number(student.gpa_accumulated).toFixed(2) : '0.00';
    }
    document.getElementById('profileAcademicClass').textContent = student.academic_class || 'Chưa xếp lớp';
    document.getElementById('profileYearAdmitted').textContent = student.year_admitted;

    // Hiển thị học phần đã học
    const passedCourses = student.passed_courses || [];
    document.getElementById('passedCoursesCount').textContent = `${passedCourses.length} học phần`;
    const passedList = document.getElementById('passedCoursesList');
    passedList.innerHTML = '';
    passedCourses.forEach(course => {
        const badge = document.createElement('div');
        badge.className = 'course-badge';
        badge.textContent = course;
        passedList.appendChild(badge);
    });

    // Hiển thị học phần chưa đạt
    const failedCourses = student.failed_courses || [];
    document.getElementById('failedCoursesCount').textContent = `${failedCourses.length} học phần`;
    const failedList = document.getElementById('failedCoursesList');
    failedList.innerHTML = '';
    failedCourses.forEach(course => {
        const badge = document.createElement('div');
        badge.className = 'course-badge failed';
        badge.textContent = course;
        failedList.appendChild(badge);
    });
}

// ========== TẢI DANH SÁCH HỌC PHẦN ĐỦ ĐIỀU KIỆN =========
async function fetchEligibleCourses(studentId) {
    const eligibleSpinner = document.getElementById('eligibleLoadingSpinner');
    const eligibleSection = document.getElementById('eligibleCoursesSection');
    const generateBtn = document.getElementById('generateBtn');
    const resultsSection = document.getElementById('resultsSection');

    if (eligibleSpinner) eligibleSpinner.style.display = 'block';
    if (eligibleSection) eligibleSection.style.display = 'none';
    if (generateBtn) {
        generateBtn.disabled = true;
    }
    if (resultsSection) resultsSection.style.display = 'none';

    try {
        const response = await fetch('/api/recommendations', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
            },
            body: JSON.stringify({
                student_id: studentId
            })
        });
        const data = await response.json();
        if (eligibleSpinner) eligibleSpinner.style.display = 'none';

        if (data.success) {
            currentRecommendation = data.data;
            displayEligibleCourses(currentRecommendation.eligible_courses || []);
            if (eligibleSection) eligibleSection.style.display = 'block';
            if (generateBtn) {
                generateBtn.disabled = false;
            }
            hideError();
            if (typeof saveState === 'function') {
                saveState();
            }
        } else {
            showError(data.error || 'Lỗi tải danh sách học phần đủ điều kiện', 'error');
        }
    } catch (error) {
        if (eligibleSpinner) eligibleSpinner.style.display = 'none';
        showError('Lỗi tải danh sách học phần đủ điều kiện: ' + error, 'error');
        console.error('Lỗi:', error);
    }
}

// ========== BƯỚC 3: TẠO GỢI Ý KẾ HOẠCH HỌC TẬP ==========
async function generateRecommendation() {
    if (!currentRecommendation) {
        showError('Không có dữ liệu gợi ý sẵn sàng', 'warning');
        return;
    }

    const generateBtn = document.getElementById('generateBtn');
    const spinnerDiv = document.getElementById('loadingSpinner');

    if (spinnerDiv) spinnerDiv.style.display = 'block';
    if (generateBtn) generateBtn.disabled = true;

    // Cho một khoảng trễ cực nhỏ để tạo cảm giác xử lý mượt mà trên UI trước khi hiển thị kết quả tức thì
    setTimeout(() => {
        if (spinnerDiv) spinnerDiv.style.display = 'none';
        if (generateBtn) generateBtn.disabled = false;
        displayRecommendationResults(currentRecommendation);
        document.getElementById('resultsSection').style.display = 'block';
        
        // Cuộn mượt đến phần kết quả gợi ý
        const resultsSection = document.getElementById('resultsSection');
        if (resultsSection) {
            resultsSection.scrollIntoView({ behavior: 'smooth' });
        }
    }, 100);
}

// ========== BƯỚC 4: HIỂN THỊ KẾT QUẢ GỢI Ý ==========
function displayRecommendationResults(data) {
    // Hiển thị danh sách học phần đủ điều kiện học ngay dưới nút "Tạo kế hoạch học tập"
    displayEligibleCourses(data.eligible_courses || []);

    // Cập nhật thống kê tóm tắt
    const courses = data.recommended_courses || [];
    document.getElementById('resultTotalCourses').textContent = courses.length;
    document.getElementById('resultTotalCredits').textContent = data.total_recommended_credits || 0;

    // Tính học kỳ tiếp theo từ dữ liệu sinh viên
    document.getElementById('resultNextSemester').textContent = data.next_semester || '-';

    // Hiển thị bảng học phần - dùng đúng tbody ID
    const tableBody = document.getElementById('recommendedCoursesList');
    if (tableBody) {
        tableBody.innerHTML = '';

        [...courses].sort((a, b) => String(a.code || '').localeCompare(String(b.code || ''), undefined, { numeric: true })).forEach((course, index) => {
            const row = document.createElement('tr');
            // Dữ liệu trả về: code, name, credits, heuristic_score, reasons (array)
            const reasonsText = (course.reasons && Array.isArray(course.reasons))
                ? course.reasons.join(', ')
                : '-';

            row.innerHTML = `
                <td>${index + 1}</td>
                <td>${course.code || '-'}</td>
                <td>${course.name || '-'}</td>
                <td>${course.credits || 0}</td>
                <td>${course.is_retake ? '<span class="status-badge status-retake">Học lại</span>' : `<span class="status-badge status-normal">Kỳ ${course.recommended_semester || data.next_semester || '-'}</span>`}</td>
                <td>${reasonsText}</td>
            `;
            tableBody.appendChild(row);
        });
    }

    displayResultWarnings(data);
    displayResultInsights(data);
    // Hiển thị chi tiết thuật toán
    renderAlgorithmExplanation(data);
}

// ========== HÀM HỖ TRỢ ==========

function renderAlgorithmExplanation(result) {
    const section = document.getElementById('algorithmDetailsSection');
    if (!section) {
        return;
    }

    const dashboard = document.getElementById('reasonsDashboardContent');
    if (dashboard && result && Array.isArray(result.recommended_courses)) {
        if (result.recommended_courses.length === 0) {
            dashboard.innerHTML = '<div class="no-courses-warning">Không có học phần đề xuất nào.</div>';
        } else {
            dashboard.innerHTML = result.recommended_courses.map(course => {
                const recSem = course.recommended_semester;
                const nextSem = result.next_semester;
                
                let statusBadge = '';
                let extraReasons = [];
                
                const isRequired = course.reasons && course.reasons.some(r => r.toLowerCase().includes('bắt buộc'));
                const isSpecElective = course.reasons && course.reasons.some(r => r.toLowerCase().includes('phù hợp chuyên ngành'));

                if (course.is_retake) {
                    statusBadge = '<span class="badge badge-danger">Học lại</span>';
                    extraReasons.push('học lại (học phần chưa đạt)');
                } else if (isSpecElective && !isRequired) {
                    statusBadge = '<span class="badge badge-primary">Tự chọn chuyên ngành</span>';
                } else if (recSem && recSem < 99) {
                    if (recSem > nextSem) {
                        statusBadge = `<span class="badge badge-info">Học vượt (Khuyến nghị: Kỳ ${recSem})</span>`;
                        extraReasons.push(`học vượt lộ trình (khuyến nghị Kỳ ${recSem})`);
                    } else if (recSem < nextSem) {
                        statusBadge = `<span class="badge badge-warning">Học trễ (Khuyến nghị: Kỳ ${recSem})</span>`;
                        extraReasons.push(`chưa học đúng học kỳ khuyến nghị (khuyến nghị Kỳ ${recSem})`);
                    } else {
                        statusBadge = `<span class="badge badge-success">Đúng tiến độ (Kỳ ${recSem})</span>`;
                        extraReasons.push('đúng học kỳ khuyến nghị');
                    }
                } else {
                    statusBadge = '<span class="badge badge-secondary">Tự do / Học phần chung</span>';
                }

                // Hợp nhất lý do nguyên bản từ backend và lý do chi tiết học vượt/học lại/học trễ
                const allReasons = [];
                if (Array.isArray(course.reasons)) {
                    course.reasons.forEach(r => {
                        const normR = r.toLowerCase().trim();
                        if (normR && !normR.includes('học kỳ khuyến nghị') && !normR.includes('học lại')) {
                            allReasons.push(r);
                        }
                    });
                }
                extraReasons.forEach(r => {
                    allReasons.push(r);
                });

                const reasonsList = allReasons.map(r => `<span class="reason-badge">${escapeHtml(r)}</span>`).join('');
                
                return `
                    <div class="reasons-card">
                        <div class="reasons-card-header">
                            <span class="course-code-tag">${escapeHtml(course.code)}</span>
                            <span class="course-name-text" title="${escapeHtml(course.name)}">${escapeHtml(course.name)}</span>
                            <span class="course-credits-tag">${course.credits} TC</span>
                        </div>
                        <div class="reasons-card-body">
                            <div class="reasons-meta">
                                ${statusBadge}
                                <span class="priority-score-tag">Điểm ưu tiên: <strong>${Math.round(course.total_priority_score || course.heuristic_score)}</strong></span>
                            </div>
                            <div class="reasons-list-container">
                                <strong>Lý do chọn:</strong>
                                <div class="reasons-badges">${reasonsList}</div>
                            </div>
                        </div>
                    </div>
                `;
            }).join('');
        }
    }

    section.style.display = 'block';
}

function displayResultWarnings(result) {
    const section = document.getElementById('resultWarningsSection');
    const list = document.getElementById('resultWarningsList');
    if (!section || !list) {
        return;
    }

    const warnings = [];
    if (result?.specialization_warning) {
        warnings.push(result.specialization_warning);
    }
    // Skip adding prerequisite_warnings explicitly to hide them from the UI
    if (Array.isArray(result?.warnings)) {
        result.warnings.forEach(item => {
            if (item && !warnings.includes(item)) {
                // Filter out prerequisite warnings
                if (!item.includes('đang thiếu tiên quyết:')) {
                    warnings.push(item);
                }
            }
        });
    }

    if (!warnings.length) {
        section.style.display = 'none';
        list.innerHTML = '';
        return;
    }

    list.innerHTML = warnings.map(item => `<div class="warning-item">${escapeHtml(item)}</div>`).join('');
    section.style.display = 'block';
}

function displayResultInsights(result) {
    const beamEl = document.getElementById('beamSearchSummary');
    const quotaEl = document.getElementById('quotaOverviewSummary');

    if (beamEl) {
        beamEl.innerHTML = result?.beam_search_details
            ? `<code>${escapeHtml(result.beam_search_details)}</code>`
            : '<span>-</span>';
    }

    if (quotaEl) {
        const quotas = result?.elective_target_quotas || {};
        const completed = result?.elective_completed_counts || {};
        const remaining = result?.elective_quota_remaining || {};
        const finalized = result?.finalized_elective_counts || {};

        const rows = ['general', 'physical', 'foundation', 'specialization'].map((key, i) => {
            const label = {
                general: 'Đại cương',
                physical: 'Thể chất',
                foundation: 'Cơ sở ngành',
                specialization: 'Chuyên ngành',
            }[key] || key;

            return `
                <tr>
                    <td class="col-stt">${i + 1}</td>
                    <td>${label}</td>
                    <td>${completed[key] ?? 0}</td>
                    <td>${quotas[key] ?? 0}</td>
                    <td>${remaining[key] ?? 0}</td>
                    <td>${finalized[key] ?? 0}</td>
                </tr>
            `;
        }).join('');

        quotaEl.innerHTML = `
            <table class="quota-table">
                <thead>
                    <tr>
                        <th class="col-stt">STT</th>
                        <th>Danh mục</th>
                        <th>Đã hoàn</th>
                        <th>Mục tiêu</th>
                        <th>Còn thiếu</th>
                        <th>Đã chọn</th>
                    </tr>
                </thead>
                <tbody>${rows}</tbody>
            </table>
        `;
    }
}

function displayEligibleCourses(courses) {
    const section = document.getElementById('eligibleCoursesSection');
    const countEl = document.getElementById('eligibleCoursesCount');
    const tbody = document.getElementById('eligibleCoursesList');
    const empty = document.getElementById('eligibleEmptyState');

    // Không phải trang students hoặc chưa có UI này
    if (!section || !countEl || !tbody || !empty) {
        return;
    }

    const list = (Array.isArray(courses) ? [...courses] : []).sort((a, b) => String(a.code || '').localeCompare(String(b.code || ''), undefined, { numeric: true }));
    countEl.textContent = String(list.length);
    tbody.innerHTML = '';

    if (!list.length) {
        empty.style.display = 'block';
        section.style.display = 'block';
        return;
    }

    empty.style.display = 'none';
    list.forEach((course, index) => {
        const row = document.createElement('tr');
        const statusLabel = course.is_retake
            ? 'Học lại'
            : `Kỳ ${course.recommended_semester || '-'}`;
        row.innerHTML = `
            <td>${index + 1}</td>
            <td>${course.code || '-'}</td>
            <td>${course.name || '-'}</td>
            <td>${course.credits ?? 0}</td>
            <td>${course.is_retake ? '<span class="status-badge status-retake">Học lại</span>' : `<span class="status-badge status-normal">${statusLabel}</span>`}</td>
            <td>${course.reasons?.join(', ') || '-'}</td>
        `;
        tbody.appendChild(row);
    });

    section.style.display = 'block';
}

/**
 * Chuẩn hóa hiển thị mục tiêu học tập
 */
function translateStudyGoal(goal) {
    const translations = {
        'đúng hạn': 'Đúng hạn',
        'học vượt': 'Học vượt'
    };
    return translations[goal?.toLowerCase()] || goal || '-';
}

/**
 * Hiện thông báo lỗi
 */
function showError(message, type = 'error') {
    showToast(message, type);
}

/**
 * Mã hóa ký tự HTML đặc biệt
 */
function escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
}

function initFlashToasts() {
    document.querySelectorAll('.flash-message[data-message]').forEach(item => {
        const message = item.dataset.message;
        const type = item.dataset.type || 'info';
        if (message) {
            showToast(message, type);
        }
        item.remove();
    });
}

function showToast(message, type = 'info', duration = 1500) {
    if (window.UIComponents && typeof window.UIComponents.showAlert === 'function') {
        const normalizedType = type === 'danger' ? 'error' : type;
        window.UIComponents.showAlert(message, { type: normalizedType, duration });
        return;
    }

    const container = document.getElementById('toastContainer');
    if (!container || !message) {
        return;
    }

    const toast = document.createElement('div');
    toast.className = `toast toast-${type}`;

    const closeBtn = document.createElement('button');
    closeBtn.className = 'toast-close';
    closeBtn.type = 'button';
    closeBtn.setAttribute('aria-label', 'Đóng thông báo');
    closeBtn.innerHTML = '&times;';

    const content = document.createElement('div');
    content.className = 'toast-message';
    content.textContent = message;

    const progress = document.createElement('div');
    progress.className = 'toast-progress';
    progress.style.animationDuration = `${duration}ms`;

    toast.appendChild(closeBtn);
    toast.appendChild(content);
    toast.appendChild(progress);
    container.appendChild(toast);

    const removeToast = () => {
        if (toast.parentNode) {
            toast.parentNode.removeChild(toast);
        }
    };

    closeBtn.addEventListener('click', removeToast);
    window.setTimeout(removeToast, duration);
}
