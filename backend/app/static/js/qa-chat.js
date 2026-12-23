/* Widget chatbot hỏi đáp học vụ: gửi câu hỏi tới /api/qa/ask và hiển thị câu trả lời.
 * Văn bản trả về luôn được escape rồi mới định dạng (danh sách "- ", mã học phần, "Kết luận:"…), không chèn HTML từ máy chủ.
 * Bằng chứng vẫn được API trả về và ghi nhật ký; giao diện chỉ hiển thị câu trả lời và giờ gửi. */
(function () {
    const root = document.getElementById('qaChat');
    if (!root) return;
    const $ = (id) => document.getElementById(id);
    const panel = $('qaChatPanel'), log = $('qaChatLog'), form = $('qaChatForm'), input = $('qaChatInput'), send = $('qaChatSend');
    const avatar = root.dataset.botAvatar || '';

    const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    const time = () => new Date().toLocaleTimeString('vi-VN', { hour: '2-digit', minute: '2-digit' });

    // Đoạn mở đầu có nhãn ("Kết luận:", "Lưu ý:", "Gợi ý:") được tô thành khối nổi bật.
    const LEADS = [['Kết luận:', 'conclusion'], ['Lưu ý:', 'note'], ['Gợi ý:', 'hint']];
    const CODE = /\b([A-Z]{2,4}\d{3,4})\b/g;

    function inline(text) {
        return esc(text).replace(CODE, '<span class="qa-code">$1</span>');
    }

    function paragraph(line) {
        const lead = LEADS.find(([label]) => line.startsWith(label));
        if (!lead) return `<p>${inline(line)}</p>`;
        const [label, kind] = lead;
        return `<p class="qa-callout qa-callout--${kind}"><span class="qa-lead qa-lead--${kind}">${esc(label)}</span>${inline(line.slice(label.length))}</p>`;
    }

    // Danh sách "- " lồng theo thụt lề (2 dấu cách một cấp, tối đa 3 cấp); danh sách con nằm trong <li> của dòng cha.
    function formatAnswer(text) {
        let html = '', depth = 0;
        const itemOpen = [];
        const close = (to) => {
            while (depth > to) {
                if (itemOpen[depth]) html += '</li>';
                html += '</ul>'; depth -= 1;
            }
        };
        for (const line of String(text).split('\n')) {
            const m = line.match(/^(\s*)- (.*)$/);
            if (m) {
                const level = Math.min(3, Math.floor(m[1].length / 2) + 1);
                if (level > depth) {
                    while (depth < level) { html += '<ul>'; depth += 1; itemOpen[depth] = false; }
                } else {
                    close(level);
                    if (itemOpen[level]) html += '</li>';
                }
                html += `<li><span class="qa-li">${inline(m[2])}</span>`;
                itemOpen[level] = true;
            } else {
                close(0);
                if (line.trim()) html += paragraph(line);
            }
        }
        close(0);
        return html;
    }

    function addMessage(kind, html, { withTime = true } = {}) {
        const row = document.createElement('div');
        row.className = `qa-row qa-row--${kind}`;
        const face = kind === 'bot' ? `<span class="qa-row__avatar"><img src="${esc(avatar)}" alt=""></span>` : '';
        row.innerHTML = `${face}<div class="qa-row__main"><div class="qa-msg__body">${html}</div>${
            withTime ? `<time class="qa-msg__time">${esc(time())}</time>` : ''}</div>`;
        log.appendChild(row);
        log.scrollTop = log.scrollHeight;
        return row;
    }

    function showSubject(students) {
        // Cố vấn: hiện sinh viên đang được hỏi (một em thì được nhớ cho câu sau; nhiều em thì chỉ cho câu này)
        const box = $('qaChatSubject');
        if (!box || root.dataset.role !== 'advisor' || !students || !students.length) return;
        box.hidden = false;
        box.innerHTML = students.length === 1
            ? `Đang hỏi về: <strong>${esc(students[0].student_id)} – ${esc(students[0].name)}</strong> (lớp ${esc(students[0].academic_class)})`
            : `Câu vừa rồi gồm <strong>${esc(students.length)} sinh viên</strong>; câu tiếp theo hãy nêu lại sinh viên.`;
    }

    async function ask(question) {
        addMessage('user', esc(question));
        const typing = addMessage('bot', '<span class="qa-typing" aria-label="Đang trả lời"><i></i><i></i><i></i></span>', { withTime: false });
        send.disabled = true;
        try {
            const response = await fetch('/api/qa/ask', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ question }) });
            const body = await response.json().catch(() => ({}));
            typing.remove();
            if (!response.ok || !body.success) {
                addMessage('bot', '<p>Mình chưa gửi được câu hỏi này. Bạn thử lại sau ít phút nhé.</p>');
                return;
            }
            showSubject(body.data.students);
            addMessage('bot', formatAnswer(body.data.answer));
        } catch (error) {
            typing.remove();
            addMessage('bot', '<p>Không kết nối được máy chủ. Bạn kiểm tra mạng rồi thử lại nhé.</p>');
        } finally {
            send.disabled = false;
            input.focus();
        }
    }

    function autoGrow() {
        input.style.height = 'auto';
        input.style.height = `${Math.min(input.scrollHeight, 126)}px`;
        input.style.overflowY = input.scrollHeight > 126 ? 'auto' : 'hidden';
    }

    function setOpen(open) {
        root.dataset.open = String(open);
        panel.hidden = !open;
        $('qaChatToggle').setAttribute('aria-expanded', String(open));
        if (open) input.focus();
    }

    $('qaChatToggle').addEventListener('click', () => setOpen(true));
    $('qaChatClose').addEventListener('click', () => setOpen(false));
    document.addEventListener('keydown', (event) => { if (event.key === 'Escape' && root.dataset.open === 'true') setOpen(false); });
    $('qaChatReset').addEventListener('click', async () => {
        await fetch('/api/qa/reset', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }).catch(() => {});
        log.querySelectorAll('.qa-row').forEach((el) => el.remove());
        const subject = $('qaChatSubject');
        if (subject) { subject.hidden = true; subject.textContent = ''; }
        input.focus();
    });
    log.addEventListener('click', (event) => {
        const chip = event.target.closest('.qa-chip');
        if (chip && !send.disabled) ask(chip.textContent.trim());
    });
    form.addEventListener('submit', (event) => {
        event.preventDefault();
        const question = input.value.trim();
        if (!question || send.disabled) return;
        input.value = '';
        autoGrow();
        ask(question);
    });
    input.addEventListener('input', autoGrow);
    input.closest('.qa-chat__composer').addEventListener('click', (event) => { if (!event.target.closest('button')) input.focus(); });
    input.addEventListener('keydown', (event) => {
        if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) { event.preventDefault(); form.requestSubmit(); }
    });
})();
