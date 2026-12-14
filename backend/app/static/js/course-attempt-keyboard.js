/*
 * Điều khiển bàn phím cho hộp thoại "Thêm học phần" (hồ sơ sinh viên + cố vấn sửa sinh viên).
 *
 *  Học kỳ        Enter → sang ô Tìm học phần
 *  Tìm học phần   ↑/↓ chọn học phần trong danh sách, Enter → sang ô Điểm (hoặc thêm ngay nếu trạng thái không cần điểm)
 *  Học phần       Enter → sang ô Điểm
 *  Điểm          Enter → thêm và nhập môn tiếp; ↑ quay về Tìm học phần; ↓ sang Trạng thái
 *  Trạng thái    ←/→ đổi trạng thái (mặc định của trình duyệt), Enter → thêm và nhập môn tiếp
 *  Esc           đóng hộp thoại (mặc định của <dialog>)
 */
(function () {
    function bindCourseAttemptKeyboard({ form, academicYear, search, courseSelect, grade, submitAndContinue }) {
        if (!form) return;

        function hasCourse() {
            return Boolean(courseSelect?.value);
        }

        function moveCourseSelection(step) {
            if (!courseSelect || courseSelect.options.length === 0) return;
            const last = courseSelect.options.length - 1;
            const current = courseSelect.selectedIndex < 0 ? 0 : courseSelect.selectedIndex;
            const next = Math.min(last, Math.max(0, current + step));
            if (next === courseSelect.selectedIndex) return;
            courseSelect.selectedIndex = next;
            courseSelect.dispatchEvent(new Event("change", { bubbles: true }));
        }

        function focusField(field) {
            if (!field) return;
            field.focus();
            if (typeof field.select === "function" && field.tagName === "INPUT") field.select();
        }

        function goToGradeOrSubmit() {
            if (!hasCourse()) {
                focusField(search);
                return;
            }
            if (grade && !grade.disabled) {
                focusField(grade);
            } else {
                submitAndContinue();
            }
        }

        form.addEventListener("keydown", (event) => {
            if (event.isComposing || event.keyCode === 229) return; // đang gõ tiếng Việt (IME)
            if (event.altKey || event.ctrlKey || event.metaKey) return;
            const target = event.target;
            const key = event.key;

            if (target === search) {
                if (key === "ArrowDown" || key === "ArrowUp") {
                    event.preventDefault();
                    moveCourseSelection(key === "ArrowDown" ? 1 : -1);
                } else if (key === "Enter") {
                    event.preventDefault();
                    goToGradeOrSubmit();
                }
                return;
            }

            if (target === academicYear && key === "Enter") {
                event.preventDefault();
                focusField(search);
                return;
            }

            if (target === courseSelect && key === "Enter") {
                event.preventDefault();
                goToGradeOrSubmit();
                return;
            }

            if (target === grade) {
                if (key === "Enter") {
                    event.preventDefault();
                    submitAndContinue();
                } else if (key === "ArrowUp") {
                    event.preventDefault();
                    focusField(search);
                } else if (key === "ArrowDown") {
                    event.preventDefault();
                    form.querySelector('input[type="radio"]:checked')?.focus();
                }
                return;
            }

            if (target instanceof HTMLInputElement && target.type === "radio" && key === "Enter") {
                event.preventDefault();
                if (grade && !grade.disabled && grade.value.trim() === "") {
                    focusField(grade);
                } else {
                    submitAndContinue();
                }
            }
        });
    }

    window.bindCourseAttemptKeyboard = bindCourseAttemptKeyboard;
})();
