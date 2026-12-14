(() => {
  'use strict';
  const root = document.querySelector('[data-class-programs]');
  if (!root) return;

  const $ = (selector) => root.querySelector(selector);
  const esc = (value) => String(value ?? '').replace(/[&<>"']/g, (ch) => (
    { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]));
  const ERRORS = {
    PROGRAM_ARCHIVED: 'Chương trình đã lưu trữ, hãy kích hoạt lại trước khi áp dụng.',
    PROGRAM_NOT_FOUND: 'Không tìm thấy chương trình đào tạo.',
    CLASS_NOT_FOUND: 'Lớp này chưa được quản trị viên tạo.',
    CLASS_LOCKED: 'Lớp đang bị khóa, hãy nhờ quản trị viên mở khóa.',
  };
  const state = { classes: [], programs: [] };

  async function api(path, options = {}) {
    const response = await fetch('/api/training-office' + path, { headers: { 'Content-Type': 'application/json' }, ...options });
    const payload = await response.json();
    if (!response.ok || !payload.success) throw new Error(ERRORS[payload.error] || payload.error || 'Không thể xử lý yêu cầu.');
    return payload.data;
  }
  const icons = () => window.lucide?.createIcons && window.lucide.createIcons();
  const unitBadge = (unit) => unit ? `<span class="toh-unit toh-unit--${(unit.color ?? 0) % 8}">${esc(unit.path)}</span>`
    : '<span class="ui-badge ui-badge--warning">Chưa có đơn vị</span>';
  const programLabel = (p) => p.program_id + (p.name ? ' - ' + p.name : '');

  function render() {
    const query = $('[data-cp-search]').value.trim().toLowerCase();
    const rows = state.classes.filter((c) => !query || [c.academic_class, c.unit?.path, c.program?.program_id, c.program?.name]
      .some((v) => String(v ?? '').toLowerCase().includes(query)));
    $('[data-cp-rows]').innerHTML = rows.map((c, i) => `<tr><td class="col-stt">${i + 1}</td><td>${esc(c.academic_class)}</td><td>${unitBadge(c.unit)}</td><td>${c.student_count}</td>
      <td>${c.program ? esc(programLabel(c.program)) : '<span class="ui-badge ui-badge--neutral">Chưa gán</span>'}</td>
      <td class="ui-table__actions"><button type="button" class="toh-tbtn ${c.program ? 'toh-tbtn--swap' : 'toh-tbtn--assign'}" data-set="${esc(c.academic_class)}">${c.program ? 'Đổi CTĐT' : 'Gán CTĐT'}</button></td></tr>`).join('')
      || '<tr><td colspan="6" class="ui-table__empty">Chưa có lớp nào.</td></tr>';
    $('[data-cp-summary]').textContent = `Hiển thị ${rows.length} / ${state.classes.length} lớp`;
    icons();
  }

  async function load() {
    const [classes, programs] = await Promise.all([api('/academic-classes'), api('/programs')]);
    state.classes = classes; state.programs = programs.filter((p) => !p.archived); render();
  }

  function openSet(code) {
    const current = state.classes.find((c) => c.academic_class === code);
    const body = document.createElement('div');
    body.className = 'toh-formgrid';
    body.innerHTML = `<label class="toh-field">Lớp<input value="${esc(code)}" disabled></label>
      <label class="toh-field">Chương trình đào tạo<select name="program">
        <option value="">Chọn chương trình</option>${state.programs.map((p) => `<option value="${esc(p.program_id)}"${current?.program?.program_id === p.program_id ? ' selected' : ''}>${esc(programLabel(p))}</option>`).join('')}</select></label>
      <p class="toh-info__note">Toàn bộ <strong>${current?.student_count ?? 0}</strong> sinh viên của lớp (kể cả sinh viên được xếp vào lớp sau này) sẽ theo chương trình này. Mỗi lớp chỉ theo một chương trình.</p>
      <p class="toh-formerr" data-err role="alert"></p>`;
    window.UIDialogs.open({ title: 'Gán chương trình đào tạo cho lớp', body, actions: [
      { label: 'Hủy', variant: 'outline' },
      { label: 'Áp dụng cho cả lớp', onClick: async () => {
        const program = body.querySelector('[name="program"]').value;
        if (!program) { body.querySelector('[data-err]').textContent = 'Hãy chọn chương trình.'; return false; }
        try {
          const result = await api(`/programs/${encodeURIComponent(program)}/apply-to-class`, { method: 'POST', body: JSON.stringify({ academic_class: code }) });
          await load();
          const text = `Đã áp dụng ${result.program_id} cho lớp ${result.academic_class}.`;
          if (window.showToast) window.showToast(text, 'success'); else window.UIDialogs.alert(text);
        } catch (err) { body.querySelector('[data-err]').textContent = err.message; return false; }
      } },
    ] });
  }

  $('[data-cp-search]').addEventListener('input', render);
  $('[data-cp-rows]').addEventListener('click', (e) => {
    const button = e.target.closest('[data-set]');
    if (button) openSet(button.dataset.set);
  });
  load().catch((err) => { $('[data-cp-summary]').textContent = err.message; });
})();
