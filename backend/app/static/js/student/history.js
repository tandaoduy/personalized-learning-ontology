(function() {
    document.body.dataset.activeRole = "student-history";

    const container = document.getElementById("historyPageContainer");
    const summaryCardContainer = document.getElementById("studentSummaryCard");
    const courseAttemptsContainer = document.getElementById("courseAttemptsContainer");

    const studentId = container?.dataset.studentId || "";
    const accountName = container?.dataset.accountName || "";

    function readInitialJson(id, fallback = null) {
        const element = document.getElementById(id);
        if (!element) return fallback;
        try {
            return JSON.parse(element.textContent);
        } catch (error) {
            console.error(`Không thể đọc dữ liệu từ #${id}:`, error);
            return fallback;
        }
    }

    const courseMap = new Map();
    let courseCatalog = readInitialJson("initialCourseData", []);
    let studentData = readInitialJson("initialStudentData", null);

    const NO_SPECIALIZATION = "Chưa chọn chuyên ngành";
    const PASS_STATUS = "Đạt";
    const NO_GRADE_STATUSES = new Set(["Miễn", "Không tính điểm"]);

    async function init() {
        if (!studentId) {
            showEmpty("Không tìm thấy thông tin sinh viên.");
            return;
        }

        try {
            if (Array.isArray(courseCatalog) && courseCatalog.length) {
                buildCourseMap();
            }

            if (studentData) {
                renderPage();
                return;
            }

            await Promise.all([
                loadCourseCatalog(),
                loadStudentProfile(studentId)
            ]);

            renderPage();
        } catch (error) {
            console.error("Error initializing history page:", error);
            showEmpty("Đã xảy ra lỗi khi tải dữ liệu kết quả học tập.");
        }
    }

    function buildCourseMap() {
        courseMap.clear();
        courseCatalog.forEach((course) => {
            const code = String(course.code || "").trim().toUpperCase();
            if (code) {
                courseMap.set(code, course);
            }
        });
    }

    async function loadCourseCatalog() {
        const response = await fetch("/api/students/courses");
        const result = await response.json();
        
        if (!result.success) {
            throw new Error(result.error || "Không thể tải danh mục học phần.");
        }
        
        courseCatalog = Array.isArray(result.data) ? result.data : [];
        buildCourseMap();
    }

    async function loadStudentProfile(id) {
        const cacheKey = `studentHistory:${id}`;
        const cached = sessionStorage.getItem(cacheKey);

        if (cached) {
            try {
                studentData = JSON.parse(cached);
                renderPage();
            } catch (_) {
                sessionStorage.removeItem(cacheKey);
            }
        }

        const response = await fetch(`/api/students/${encodeURIComponent(id)}`);
        const result = await response.json();

        if (!result.success) {
            if (!studentData) {
                studentData = null;
            }
            return;
        }

        studentData = result.data;
        sessionStorage.setItem(cacheKey, JSON.stringify(studentData));
        renderPage();
    }

    function showEmpty(message) {
        if (courseAttemptsContainer) {
            courseAttemptsContainer.innerHTML = `<div class="learning-empty-state"><p>${escapeHtml(message)}</p></div>`;
        }
    }

    function formatGrade(value) {
        const num = Number(value);
        return isNaN(num) ? "0.0" : num.toFixed(1);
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

    function getStatusClass(status) {
        if (status === "Đạt") return "status-pass";
        if (status === "Chưa đạt") return "status-fail";
        return "status-exempt";
    }

    function escapeHtml(value) {
        return String(value ?? "")
            .replaceAll("&", "&amp;")
            .replaceAll("<", "&lt;")
            .replaceAll(">", "&gt;")
            .replaceAll('"', "&quot;")
            .replaceAll("'", "&#039;");
    }


    // semester_taken is the semester inside the recorded academic year.
    // actual_term is only used to order attempts across the whole study path.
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

    function calculateAcademicMetrics(attempts) {
        const courseSummaryMap = {};
        
        attempts.forEach(attempt => {
            const key = attempt.code;
            if (!key) return;
            
            if (!courseSummaryMap[key]) {
                const courseInfo = courseMap.get(attempt.code);
                courseSummaryMap[key] = {
                    code: attempt.code,
                    name: attempt.name,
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
        }, 0);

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

    function renderPage() {
        if (!studentData) {
            showEmpty("Hồ sơ học tập trống. Vui lòng cập nhật hồ sơ ở mục Hồ sơ của bạn.");
            return;
        }

        const attempts = (studentData.course_attempts || []).map(a => ({
            ...a,
            code: a.course_code,
            name: a.course_name
        }));
        const metrics = calculateAcademicMetrics(attempts);

        // Render Summary Card
        const studentName = studentData.name || accountName || "";
        const initials = studentName.split(" ").pop()?.[0]?.toUpperCase() || "S";
        const major = studentData.program_name || studentData.major || "";
        const specialization = studentData.specialization || "";
        const academicClass = studentData.academic_class || "";
        const currentSemester = studentData.current_semester || "";
        const yearAdmitted = studentData.year_admitted || "";
        const targetGoal = studentData.study_goal || "";

        summaryCardContainer.style.display = "block";
        // Chỉ hiện chuyên ngành khi sinh viên đã có chuyên ngành.
        const hasSpecialization = Boolean(specialization) && specialization !== NO_SPECIALIZATION && specialization !== "-";
        const onTime = String(targetGoal).trim().toLowerCase() === "đúng hạn";
        const infoItem = (icon, label, value) => `
            <div class="hx-info">
                <span class="hx-info__icon">${icon}</span>
                <div><span class="hx-info__label">${label}</span><span class="hx-info__value">${escapeHtml(value || "-")}</span></div>
            </div>`;
        const svg = (path) => `<svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${path}</svg>`;
        const ICON = {
            major: svg('<path d="M22 10v6M2 10l10-5 10 5-10 5z"></path><path d="M6 12v5c3 3 9 3 12 0v-5"></path>'),
            spec: svg('<circle cx="12" cy="12" r="10"></circle><circle cx="12" cy="12" r="6"></circle><circle cx="12" cy="12" r="2"></circle>'),
            cls: svg('<path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"></path><circle cx="9" cy="7" r="4"></circle><path d="M23 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75"></path>'),
            year: svg('<rect x="3" y="4" width="18" height="18" rx="2"></rect><path d="M16 2v4M8 2v4M3 10h18"></path>'),
        };
        summaryCardContainer.innerHTML = `
            <div class="hx-card">
                <div class="hx-hero">
                    <div class="hx-hero__avatar">${escapeHtml(initials)}</div>
                    <div class="hx-hero__id">
                        <h1>${escapeHtml(studentName)}</h1>
                        <p>Mã sinh viên <strong>${escapeHtml(studentData.student_id || studentId)}</strong>${academicClass ? ` · Lớp <strong>${escapeHtml(academicClass)}</strong>` : ""}</p>
                    </div>
                    <button class="hx-print" id="printTranscriptBtn" type="button">
                        ${svg('<polyline points="6 9 6 2 18 2 18 9"></polyline><path d="M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2"></path><rect x="6" y="14" width="12" height="8"></rect>')}
                        In bảng điểm
                    </button>
                </div>
                <div class="hx-stats">
                    <div class="hx-stat hx-stat--blue"><span class="hx-stat__label">Tín chỉ tích lũy</span><span class="hx-stat__value">${escapeHtml(String(metrics.totalCredits))}</span></div>
                    <div class="hx-stat hx-stat--green"><span class="hx-stat__label">Điểm TB tích lũy</span><span class="hx-stat__value">${escapeHtml(String(metrics.gpa))}</span></div>
                    <div class="hx-stat hx-stat--violet"><span class="hx-stat__label">Học kỳ hiện tại</span><span class="hx-stat__value">Kỳ ${escapeHtml(currentSemester)}</span></div>
                    <div class="hx-stat ${onTime ? "hx-stat--teal" : "hx-stat--amber"}"><span class="hx-stat__label">Mục tiêu</span><span class="hx-stat__value hx-stat__value--text">${escapeHtml(targetGoal || "-")}</span></div>
                </div>
                <div class="hx-infos">
                    ${infoItem(ICON.major, "Ngành học", major)}
                    ${hasSpecialization ? infoItem(ICON.spec, "Chuyên ngành", specialization) : ""}
                    ${infoItem(ICON.cls, "Lớp", academicClass)}
                    ${infoItem(ICON.year, "Năm vào học", String(yearAdmitted || ""))}
                </div>
            </div>
        `;

        // Render Attempts Table
        courseAttemptsContainer.innerHTML = "";
        
        if (!attempts.length) {
            showEmpty("Chưa có lịch sử học phần.");
            return;
        }

        const groups = new Map();
        attempts.forEach(attempt => {
            const actualTerm = Number(attempt.actual_term || 0);
            const semesterTaken = Number(attempt.semester_taken || 0);
            const academicYear = attempt.academic_year || "";
            const groupKey = `${actualTerm}|${semesterTaken}|${academicYear}`;
            if (!groups.has(groupKey)) {
                groups.set(groupKey, {
                    semesterTaken,
                    actualTerm,
                    academicYear,
                    items: []
                });
            }
            groups.get(groupKey).items.push(attempt);
        });

        const sortedGroups = Array.from(groups.values()).sort((a, b) => {
            return (Number(a.actualTerm) || 0) - (Number(b.actualTerm) || 0);
        });

        // Số liệu tích lũy ở mỗi học kỳ tính từ kỳ đầu tiên đến hết kỳ đó.
        const attemptsToDate = [];
        sortedGroups.forEach(group => {
            attemptsToDate.push(...group.items);
            const cumulative = calculateAcademicMetrics(attemptsToDate);
            const semesterGpa = calculateSemesterGpa(group.items);
            const gpaTone = (gpa) => (Number(gpa) >= 5 ? "hx-sum--green" : "hx-sum--red");

            const groupDiv = document.createElement("div");
            groupDiv.className = "semester-group";
            
            const groupHeader = document.createElement("div");
            groupHeader.className = "semester-group-header";
            groupHeader.innerHTML = `
                <span class="hx-sem__title">${escapeHtml(getSemesterLabel(group.semesterTaken))}</span>
                <span class="hx-sem__year">Năm học ${escapeHtml(group.academicYear || "Chưa cập nhật")}</span>
                <span class="hx-sem__count">${group.items.length} học phần</span>
            `;
            groupDiv.appendChild(groupHeader);

            const tableContainer = document.createElement("div");
            tableContainer.className = "learning-attempt-table";
            
            const table = document.createElement("table");
            table.dataset.pagination = "off";
            table.innerHTML = `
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
                <tbody></tbody>
            `;
            
            const tbody = table.querySelector("tbody");
            
            group.items
                .sort((a, b) => {
                    const codeDiff = String(a.code || "").localeCompare(String(b.code || ""), undefined, { numeric: true });
                    if (codeDiff !== 0) return codeDiff;
                    return Number(a.attempt_number || 1) - Number(b.attempt_number || 1);
                })
                .forEach((attempt, index) => {
                    const courseInfo = courseMap.get(attempt.code);
                    const credits = courseInfo ? courseInfo.credits : "-";
                    
                    const row = document.createElement("tr");
                    row.innerHTML = `
                        <td style="text-align: center;">${index + 1}</td>
                        <td><strong>${escapeHtml(attempt.code)}</strong></td>
                        <td>${escapeHtml(attempt.name)}</td>
                        <td style="text-align: center;">${escapeHtml(String(credits))}</td>
                        <td style="text-align: center;">${escapeHtml(formatGradeDisplay(attempt))}</td>
                        <td style="text-align: center;"><span class="attempt-status-badge ${getStatusClass(attempt.status)}">${escapeHtml(attempt.status)}</span></td>
                    `;
                    tbody.appendChild(row);
                });
                
            tableContainer.appendChild(table);
            groupDiv.appendChild(tableContainer);
            
            const groupFooter = document.createElement("div");
            groupFooter.className = "semester-group-footer";
            groupFooter.innerHTML = `
                <div class="hx-sum hx-sum--blue"><span>Tổng số tín chỉ học kỳ</span><strong>${calculateSemesterCredits(group.items)}</strong></div>
                <div class="hx-sum hx-sum--blue"><span>Tổng số tín chỉ tích lũy</span><strong>${cumulative.totalCredits}</strong></div>
                <div class="hx-sum ${gpaTone(semesterGpa)}"><span>Điểm trung bình học kỳ hệ 10</span><strong>${semesterGpa}</strong></div>
                <div class="hx-sum ${gpaTone(cumulative.gpa)}"><span>Điểm trung bình tích lũy hệ 10</span><strong>${cumulative.gpa}</strong></div>
            `;
            groupDiv.appendChild(groupFooter);
            courseAttemptsContainer.appendChild(groupDiv);
        });
        
        const printBtn = document.getElementById("printTranscriptBtn");
        if (printBtn) {
            // Remove old listeners to avoid multiple fires if renderPage is called multiple times
            const newPrintBtn = printBtn.cloneNode(true);
            printBtn.parentNode.replaceChild(newPrintBtn, printBtn);
            newPrintBtn.addEventListener("click", () => {
                preparePrintTemplate(metrics, attempts);
                window.print();
            });
        }
    }
    
    function preparePrintTemplate(metrics, attempts) {
        let printSection = document.getElementById("printSection");
        if (!printSection) {
            printSection = document.createElement("div");
            printSection.id = "printSection";
            document.body.appendChild(printSection);
        }
        
        const studentName = studentData.name || accountName || "";
        const major = studentData.program_name || studentData.major || "";
        const academicClass = studentData.academic_class || "";
        const studentIdToDisplay = studentData.student_id || studentId || "";
        
        const yearAdmitted = studentData.year_admitted || "";
        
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
            <table class="print-table">
                <thead>
                    <tr>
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
                    <td colspan="4" style="text-align: left;">${getSemesterLabel(group.semesterTaken)} năm học ${group.academicYear || "-"}</td>
                </tr>
            `;
            
            group.items
                .sort((a, b) => {
                    const termDiff = Number(a.actual_term || 0) - Number(b.actual_term || 0);
                    if (termDiff !== 0) return termDiff;
                    const attemptDiff = Number(a.attempt_number || 1) - Number(b.attempt_number || 1);
                    if (attemptDiff !== 0) return attemptDiff;
                    return String(a.code || "").localeCompare(String(b.code || ""));
                })
                .forEach(attempt => {
                    const courseInfo = courseMap.get(attempt.code);
                    const credits = courseInfo ? courseInfo.credits : "";
                    const gradeToDisplay = formatGradeDisplay(attempt);
                    
                    tableHtml += `
                        <tr>
                            <td class="text-center">${escapeHtml(attempt.code)}</td>
                            <td>${escapeHtml(attempt.name)}</td>
                            <td class="text-center">${escapeHtml(String(credits))}</td>
                            <td class="text-center">${escapeHtml(gradeToDisplay)}</td>
                        </tr>
                    `;
                });
                
            tableHtml += `
                <tr class="print-group-footer">
                    <td colspan="3" style="text-align: left;"><strong>Số tín chỉ đạt trong học kỳ:</strong></td>
                    <td class="text-center"><strong>${groupMetrics.totalCredits}</strong></td>
                </tr>
                <tr class="print-group-footer">
                    <td colspan="3" style="text-align: left;"><strong>ĐVHT TL/ĐTB TL cộng/ĐTB HK:</strong></td>
                    <td class="text-center"><strong>${cumulativeMetrics.totalCredits} | ${cumulativeMetrics.gpa} | ${semesterGpa}</strong></td>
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
        
        printSection.innerHTML = `
            <div class="print-table-wrapper">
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
            </div>
        `;
    }
    
    init();
})();
