/* Widget chatbot hỏi đáp học vụ: gửi câu hỏi tới /api/qa/ask, hiển thị câu trả lời và bằng chứng.
 * Văn bản trả về luôn được escape rồi mới định dạng (danh sách "- "), không chèn HTML từ máy chủ. */
(function () {
    const root = document.getElementById('qaChat');
    if (!root) return;
    const $ = (id) => document.getElementById(id);
    const panel = $('qaChatPanel'), log = $('qaChatLog'), form = $('qaChatForm'), input = $('qaChatInput'), send = $('qaChatSend');
    const SOURCE = { ontology: 'Ontology', rule: 'Quy tắc hệ thống', student_record: 'Hồ sơ sinh viên', agent_run: 'Lần chạy Agent' };
    const MAX_TRIPLES = 8;

    const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

    function formatAnswer(text) {
        let html = '', depth = 0;
        const close = (to) => { while (depth > to) { html += '</ul>'; depth -= 1; } };
        for (const line of String(text).split('\n')) {
            const m = line.match(/^(\s*)- (.*)$/);
            if (m) {
                const level = m[1].length >= 2 ? 2 : 1;
                while (depth < level) { html += '<ul>'; depth += 1; }
                close(level);
                html += `<li>${esc(m[2])}</li>`;
            } else {
                close(0);
                if (line.trim()) html += `<p>${esc(line)}</p>`;
            }
        }
        close(0);
        return html;
    }

    function evidenceHtml(data) {
        const facts = (data.facts || []).map((f) => `<li>${f.kind === 'course' ? 'Học phần' : 'Số tín chỉ'} <b>${esc(f.value)}</b> ← ${f.evidence_ids.map(esc).join(', ')}</li>`).join('');
        const items = (data.evidence || []).map((e) => {
            const rows = (e.triples || []).slice(0, MAX_TRIPLES).map((t) => `<tr><td>${esc(t[0])}</td><td>${esc(t[1])}</td><td>${esc(t[2])}</td></tr>`).join('');
            const more = (e.triples || []).length > MAX_TRIPLES ? `<div>… và ${(e.triples.length - MAX_TRIPLES)} bộ ba khác</div>` : '';
            return `<div class="qa-evidence__item"><header><span>${esc(e.label)}</span><span class="qa-evidence__src">${esc(SOURCE[e.source] || e.source)}</span></header>
                <div class="qa-evidence__id">${esc(e.evidence_id)}${e.query_id ? ' · truy vấn ' + esc(e.query_id) : ''}</div>
                ${e.detail ? `<div>${esc(e.detail)}</div>` : ''}${rows ? `<table>${rows}</table>` : ''}${more}</div>`;
        }).join('');
        const version = data.ontology_version ? `<p class="qa-evidence__id">Phiên bản ontology: ${esc(data.ontology_version)}</p>` : '';
        return (facts ? `<p><b>Dữ kiện trong câu trả lời và bằng chứng:</b></p><ul class="qa-evidence__facts">${facts}</ul>` : '')
            + (items || '<p>Câu trả lời không nêu dữ kiện học vụ nào.</p>') + version;
    }

    function addMessage(kind, html) {
        const el = document.createElement('div');
        el.className = `qa-msg qa-msg--${kind}`;
        el.innerHTML = `<div class="qa-msg__body">${html}</div>`;
        log.appendChild(el);
        log.scrollTop = log.scrollHeight;
        return el;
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

    // Ai đã hiểu câu hỏi (dữ kiện luôn lấy từ ontology/bộ máy gợi ý, không từ LLM).
    function parserLabel(parser) {
        const p = String(parser || '');
        if (p.startsWith('llm')) return 'hiểu câu hỏi bằng Gemini';
        if (p.includes('fallback')) return 'hiểu câu hỏi bằng bộ luật (Gemini lỗi)';
        return 'hiểu câu hỏi bằng bộ luật';
    }

    function addAnswer(data) {
        showSubject(data.students);
        const badge = data.refused ? '<span class="qa-badge qa-badge--refused">Từ chối / ngoài phạm vi</span>'
            : '<span class="qa-badge qa-badge--ok">Đã kiểm chứng</span>';
        const hasEvidence = (data.evidence || []).length > 0;
        const el = addMessage('bot', `${formatAnswer(data.answer)}
            <div class="qa-msg__meta">${badge}${hasEvidence ? '<button type="button" class="qa-msg__evidence-toggle">Xem bằng chứng</button>' : ''}
                <span>${esc(parserLabel(data.parser))} · ${esc((Number(data.latency_ms) / 1000).toFixed(1))} giây</span></div>
            ${hasEvidence ? `<div class="qa-evidence" hidden>${evidenceHtml(data)}</div>` : ''}`);
        const toggle = el.querySelector('.qa-msg__evidence-toggle');
        toggle?.addEventListener('click', () => {
            const box = el.querySelector('.qa-evidence');
            box.hidden = !box.hidden;
            toggle.textContent = box.hidden ? 'Xem bằng chứng' : 'Ẩn bằng chứng';
        });
    }

    async function ask(question) {
        addMessage('user', esc(question));
        const typing = addMessage('bot', '<span class="qa-typing">Đang tra cứu chương trình đào tạo…</span>');
        send.disabled = true;
        try {
            const response = await fetch('/api/qa/ask', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ question }) });
            const body = await response.json().catch(() => ({}));
            typing.remove();
            if (!response.ok || !body.success) {
                addMessage('bot', `<p>Không gửi được câu hỏi (${esc(body.error || response.status)}). Bạn thử lại sau nhé.</p>`);
                return;
            }
            addAnswer(body.data);
        } catch (error) {
            typing.remove();
            addMessage('bot', '<p>Không kết nối được máy chủ. Bạn thử lại sau nhé.</p>');
        } finally {
            send.disabled = false;
            input.focus();
        }
    }

    function setOpen(open) {
        root.dataset.open = String(open);
        panel.hidden = !open;
        $('qaChatToggle').setAttribute('aria-expanded', String(open));
        if (open) input.focus();
    }

    $('qaChatToggle').addEventListener('click', () => setOpen(true));
    $('qaChatClose').addEventListener('click', () => setOpen(false));
    $('qaChatReset').addEventListener('click', async () => {
        await fetch('/api/qa/reset', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }).catch(() => {});
        log.querySelectorAll('.qa-msg').forEach((el, i) => { if (i > 0) el.remove(); });
        const subject = $('qaChatSubject');
        if (subject) { subject.hidden = true; subject.textContent = ''; }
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
        ask(question);
    });
    input.addEventListener('keydown', (event) => {
        if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); form.requestSubmit(); }
    });
})();
