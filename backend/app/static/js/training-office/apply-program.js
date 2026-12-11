(() => {
  'use strict';
  const ERRORS = {
    PROGRAM_ARCHIVED: 'Chương trình đã lưu trữ, hãy kích hoạt lại trước khi áp dụng.',
    CLASS_NOT_FOUND: 'Lớp này chưa được quản trị viên tạo.',
    PROGRAM_NOT_FOUND: 'Không tìm thấy chương trình đào tạo.',
    INVALID_CLASS_CODE: 'Mã lớp không hợp lệ.',
  };
  const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  async function api(path, options = {}) {
    const response = await fetch('/api/training-office' + path, { headers: { 'Content-Type': 'application/json' }, ...options });
    const payload = await response.json();
    if (!response.ok || !payload.success) throw new Error(ERRORS[payload.error] || payload.error || 'Không thể xử lý yêu cầu.');
    return payload.data;
  }

  document.addEventListener('click', async (event) => {
    const button = event.target.closest('[data-apply-program]');
    if (!button) return;
    const programId = button.dataset.applyProgram;
    let classes;
    try { classes = await api('/academic-classes'); } catch (err) { return window.UIDialogs.alert(err.message); }
    const body = document.createElement('div');
    body.className = 'toh-formgrid';
    body.innerHTML = `<p class="toh-dialog__warn">Chương trình <strong>${esc(programId)}</strong> sẽ được gán cho lớp được chọn và toàn bộ sinh viên của lớp đó trong ontology.</p>
      <label class="toh-field">Lớp hành chính<select name="class">${classes.map((c) => `<option value="${esc(c.academic_class)}">${esc(c.academic_class)}${c.unit ? ' · ' + esc(c.unit.path) : ''} (${c.student_count} SV)${c.program ? ' — đang theo ' + esc(c.program.program_id) : ''}</option>`).join('') || '<option value="">Chưa có lớp nào</option>'}</select></label>
      <p class="toh-info__note">Mỗi lớp chỉ theo một chương trình; một chương trình có thể áp dụng cho nhiều lớp. Chọn lớp đang theo chương trình khác sẽ thay thế chương trình đó.</p>
      <p class="toh-formerr" data-err role="alert"></p>`;
    window.UIDialogs.open({ title: 'Áp dụng CTĐT cho cả lớp', body, actions: [
      { label: 'Hủy', variant: 'outline' },
      { label: 'Áp dụng', onClick: async () => {
        const value = body.querySelector('[name="class"]').value;
        if (!value) { body.querySelector('[data-err]').textContent = 'Hãy chọn lớp.'; return false; }
        const ok = await window.UIDialogs.confirm({ title: 'Xác nhận áp dụng', confirmLabel: 'Áp dụng',
          message: `Áp dụng chương trình ${programId} cho lớp ${value}? Thay đổi được ghi vào ontology.` });
        if (!ok) return false;
        try {
          const result = await api(`/programs/${encodeURIComponent(programId)}/apply-to-class`, { method: 'POST', body: JSON.stringify({ academic_class: value }) });
          const text = `Đã áp dụng ${result.program_id} cho lớp ${result.academic_class} (${result.students_updated} sinh viên trong ontology).`;
          if (window.showToast) window.showToast(text, 'success'); else window.UIDialogs.alert(text);
        } catch (err) { body.querySelector('[data-err]').textContent = err.message; return false; }
      } },
    ] });
  });
})();
