document.addEventListener("DOMContentLoaded", async () => {
    document.body.dataset.activeRole = "student";

    const progressDashboard = document.getElementById("progressDashboard");
    if (!progressDashboard) return;

    const studentId = progressDashboard.dataset.studentId;
    if (!studentId) return;

    try {
        const initialStudent = JSON.parse(document.getElementById("initialDashboardStudentData")?.textContent || "null");
        const initialCourses = JSON.parse(document.getElementById("initialDashboardCourseData")?.textContent || "[]");
        if (initialStudent && Array.isArray(initialCourses) && initialCourses.length) {
            renderProgress(initialStudent, initialCourses);
        }
    } catch (error) {
        console.warn("Initial dashboard data is unavailable:", error);
    }

    startLiveProgress(studentId);
});

const PROGRESS_REFRESH_MS = 5000;

// Tự cập nhật "Tổng quan" không cần tải lại trang: hỏi máy chủ định kỳ khi trang đang hiển thị và hỏi ngay khi
// người dùng quay lại trang. Chỉ vẽ lại khi dữ liệu thật sự thay đổi.
function startLiveProgress(studentId) {
    let catalog = null;
    let lastSignature = "";
    let loading = false;
    let timer = null;

    async function getJson(url) {
        const response = await fetch(url, { cache: "no-store" });
        if (response.status === 401 || response.status === 403) stop(); // hết phiên: không hỏi tiếp
        const body = await response.json();
        return body.success && body.data ? body.data : null;
    }

    async function refresh(reloadCatalog = false) {
        if (loading || document.hidden) return;
        loading = true;
        try {
            const [student, courses] = await Promise.all([
                getJson(`/api/students/${encodeURIComponent(studentId)}`),
                reloadCatalog || !catalog ? getJson("/api/students/courses") : catalog,
            ]);
            if (courses) catalog = courses;
            if (!student || !catalog) return;
            const signature = JSON.stringify([student.course_attempts || [], student.program_credits || null,
                catalog.map(c => [c.code, c.credits, Boolean(c.excluded_from_accumulation)])]);
            if (signature === lastSignature) return;
            renderProgress(student, catalog);
            lastSignature = signature;
        } catch (error) {
            console.warn("Chưa cập nhật được tổng quan, sẽ thử lại:", error);
        } finally {
            loading = false;
        }
    }

    function stop() {
        window.clearInterval(timer);
        timer = null;
    }

    function resume() {
        if (document.hidden) { stop(); return; }
        if (!timer) timer = window.setInterval(() => refresh(), PROGRESS_REFRESH_MS);
        refresh(true);
    }

    document.addEventListener("visibilitychange", resume);
    window.addEventListener("pageshow", event => { if (event.persisted) resume(); }); // quay lại bằng nút Back
    resume();
}

function renderProgress(studentData, courseCatalog) {
    const attempts = studentData.course_attempts || [];
    // Create a map of course codes to their credit values
    const courseCredits = {};
    // Học phần Phòng Đào tạo đánh dấu "Không tính vào điểm trung bình tích lũy".
    const nonAccumulated = new Set();
    courseCatalog.forEach(course => {
        if (course.code) {
            courseCredits[course.code] = Number(course.credits) || 0;
            if (course.excluded_from_accumulation) nonAccumulated.add(course.code);
        }
    });

    const courseSummaryMap = {};

    // Process attempts to find best status per course
    attempts.forEach(attempt => {
        const code = attempt.course_code;
        if (!courseSummaryMap[code]) {
            courseSummaryMap[code] = {
                code: code,
                name: attempt.course_name,
                hasPassed: false,
                isFailed: false,
                isExempt: false,
                bestGrade: null,
                credits: courseCredits[code] || 0
            };
        }
        
        const entry = courseSummaryMap[code];
        const status = attempt.status;

        if (["Đạt", "Miễn", "Không tính điểm"].includes(status)) {
            entry.hasPassed = true;
            entry.isFailed = false; // Reset fail status if they passed eventually
            if (status === "Miễn" || status === "Không tính điểm") {
                entry.isExempt = true;
            }
            if (attempt.grade_specified && status === "Đạt") {
                const g = parseFloat(attempt.grade);
                if (!isNaN(g) && (entry.bestGrade === null || g > entry.bestGrade)) {
                    entry.bestGrade = g;
                }
            }
        } else if (status === "Chưa đạt" && !entry.hasPassed) {
            entry.isFailed = true;
        }
    });

    let passedCredits = 0;
    let failedCredits = 0;
    
    let totalGradePoints = 0;
    let totalCreditsForGpa = 0;

    Object.values(courseSummaryMap).forEach(course => {
        const isNonAcc = nonAccumulated.has(course.code);
        
        if (course.hasPassed) {
            if (!isNonAcc) {
                passedCredits += course.credits;
                if (course.bestGrade !== null && course.credits > 0 && !course.isExempt) {
                    totalGradePoints += course.bestGrade * course.credits;
                    totalCreditsForGpa += course.credits;
                }
            }
        } else if (course.isFailed) {
            if (!isNonAcc) {
                failedCredits += course.credits;
            }
        }
    });

    // Bậc tiếng Anh được miễn vì đã đạt bậc cao hơn vẫn được cộng tín chỉ (khớp tín chỉ tích lũy của máy chủ).
    const passedCodes = Object.values(courseSummaryMap).filter(c => c.hasPassed).map(c => c.code);
    const credited = new Set(window.EnglishLevels.creditedCodes(passedCodes));
    passedCredits += window.EnglishLevels.creditedCredits(passedCodes, code => courseCredits[code], code => nonAccumulated.has(code));
    Object.values(courseSummaryMap).forEach(course => {
        if (credited.has(course.code) && course.isFailed && !nonAccumulated.has(course.code)) failedCredits -= course.credits;
    });

    const gpa = totalCreditsForGpa > 0 ? (totalGradePoints / totalCreditsForGpa).toFixed(2) : "0.00";

    // Update UI Stats
    document.getElementById("statPassedCredits").textContent = passedCredits;
    document.getElementById("statFailedCredits").textContent = failedCredits;
    document.getElementById("statGpa").textContent = gpa;

    // "Chưa học" = tổng tín chỉ CTĐT của chính sinh viên trừ phần đã đạt và chưa đạt. Học phần nằm trong tổng CTĐT
    // nhưng không tính tích lũy (vd. Nhập môn ngành) khi đã đạt cũng không còn là "chưa học".
    const program = studentData.program_credits;
    const passedOutsideAccumulation = Object.entries(program?.non_accumulated || {})
        .reduce((sum, [code, credits]) => sum + (courseSummaryMap[code]?.hasPassed ? Number(credits) || 0 : 0), 0);
    let remainingCredits = program
        ? Math.max(0, program.total - passedCredits - failedCredits - passedOutsideAccumulation)
        : 0;
    // Chưa có CTĐT và chưa học gì: vẫn vẽ vòng xám thay vì để trống.
    if (!program && !passedCredits && !failedCredits) remainingCredits = 1;

    // Draw Chart
    const ctx = document.getElementById("progressChart");
    if (!ctx) return;

    document.getElementById("chartCenterText").innerHTML = `
        <span class="chart-center-value">${passedCredits}</span>
        <span class="chart-center-label">TC đã đạt</span>
    `;

    // Đã có biểu đồ: đổi số liệu tại chỗ, không vẽ lại từ đầu.
    if (window.progressChartInstance) {
        window.progressChartInstance.$noProgram = !program && !passedCredits && !failedCredits;
        window.progressChartInstance.data.datasets[0].data = [passedCredits, failedCredits, remainingCredits];
        window.progressChartInstance.update();
        return;
    }

    // Only draw if Chart.js is loaded
    if (typeof Chart !== 'undefined') {
        window.progressChartInstance = new Chart(ctx, {
            type: 'doughnut',
            data: {
                labels: ['Đã đạt / Miễn', 'Chưa đạt', 'Chưa học'],
                datasets: [{
                    data: [passedCredits, failedCredits, remainingCredits],
                    backgroundColor: [
                        '#16a34a', // green-600
                        '#dc2626', // red-600
                        '#e2e8f0', // slate-200 (gray)
                    ],
                    borderWidth: 0,
                    hoverOffset: 4
                }]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                cutout: '78%',
                plugins: {
                    legend: {
                        display: false // Hide legend to save space
                    },
                    tooltip: {
                        callbacks: {
                            label: function(context) {
                                if (window.progressChartInstance?.$noProgram) return 'Chưa có dữ liệu';
                                return ` ${context.label}: ${context.raw} tín chỉ`;
                            }
                        }
                    }
                }
            }
        });
        window.progressChartInstance.$noProgram = !program && !passedCredits && !failedCredits;
    }
}
