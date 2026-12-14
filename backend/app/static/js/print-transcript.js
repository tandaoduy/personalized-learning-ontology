/* Chia bảng điểm thành các trang A4 có 2 cột: in hết cột trái rồi sang cột phải, hết cột phải mới sang trang mới.
   Tự chia thay vì dùng column-count của CSS vì Firefox không chia đúng cột khi bảng kéo dài qua nhiều trang. */
(function () {
    // Chiều cao dùng được mỗi trang: A4 (297mm) trừ lề 12mm hai đầu, chừa thêm khoảng an toàn.
    const COLUMN_HEIGHT_MM = 262;

    function outerHeight(element) {
        return element.getBoundingClientRect().height;
    }

    /** html: khối .print-header, .print-student-info, table.print-table--transcript và .print-signature. */
    function render(container, html) {
        // Dựng thử ngoài màn hình với đúng bề rộng một cột để đo chiều cao.
        const stage = document.createElement("div");
        stage.className = "transcript";
        stage.style.cssText = "position:absolute;left:-10000px;top:0;visibility:hidden";
        stage.innerHTML = `<div class="transcript-col">${html}</div><div style="height:${COLUMN_HEIGHT_MM}mm"></div>`;
        document.body.appendChild(stage);

        const limit = outerHeight(stage.lastElementChild);
        const table = stage.querySelector(".print-table--transcript");
        const head = table.tHead;
        const headHeight = outerHeight(head);
        const intro = [...stage.querySelectorAll(".print-header, .print-student-info")];
        const introHeight = intro.length
            ? intro.at(-1).getBoundingClientRect().bottom - intro[0].getBoundingClientRect().top : 0;
        const signature = stage.querySelector(".print-signature");
        const signatureHeight = outerHeight(signature);
        const rows = [...table.tBodies[0].rows].map((row) => ({ row, height: outerHeight(row) }));

        // Gom dòng thành khối không tách rời: tên học kỳ đi với học phần đầu, hai dòng tổng kết đi với học phần cuối.
        const blocks = [];
        let joinNext = false;
        rows.forEach(({ row, height }) => {
            const isFooter = row.classList.contains("print-group-footer");
            if (blocks.length && (joinNext || isFooter)) {
                blocks.at(-1).rows.push(row);
                blocks.at(-1).height += height;
            } else {
                blocks.push({ rows: [row], height });
            }
            joinNext = row.classList.contains("print-group-header");
        });

        const columns = [];
        let body = null;
        let used = 0;
        const newColumn = () => {
            const column = document.createElement("div");
            column.className = "transcript-col";
            columns.push(column);
            body = null;
            used = 0;
            return column;
        };

        newColumn().append(...intro);
        used = introHeight;
        blocks.forEach((block) => {
            const needed = block.height + (body ? 0 : headHeight);
            if (used + needed > limit && used > 0) newColumn();
            if (!body) {
                const part = table.cloneNode(false);
                body = document.createElement("tbody");
                part.append(head.cloneNode(true), body);
                columns.at(-1).append(part);
                used += headHeight;
            }
            body.append(...block.rows);
            used += block.height;
        });
        if (used + signatureHeight > limit) newColumn();
        columns.at(-1).append(signature);
        stage.remove();

        const transcript = document.createElement("div");
        transcript.className = "transcript";
        for (let i = 0; i < columns.length; i += 2) {
            const page = document.createElement("div");
            page.className = "transcript-page";
            page.append(...columns.slice(i, i + 2));
            transcript.append(page);
        }
        // Khổ giấy chỉ áp dụng cho bảng điểm; báo cáo khác in đè lên container thì quy tắc này mất theo.
        const pageRule = document.createElement("style");
        pageRule.textContent = "@page { size: A4 portrait; margin: 12mm; }";
        container.replaceChildren(pageRule, transcript);
    }

    window.TranscriptPrint = { render };
})();
