/** Hộp thoại xem trước thay đổi khung CTĐT: học phần thêm/bỏ/đổi và số sinh viên bị ảnh hưởng trước khi lưu. */
(() => {
  'use strict';
  const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const kindText = (k) => (k === 'elective' ? 'Tự chọn' : 'Bắt buộc');

  const tile = (value, label, tone = '') => `<div class="cp-tile ${tone}"><b>${value}</b><span>${label}</span></div>`;

  function section(tone, title, icon, rows, line) {
    if (!rows.length) return '';
    return `<section class="cp-group cp-group--${tone}">
      <h4><span class="cp-group__icon">${icon}</span>${title}<em>${rows.length}</em></h4>
      <ul>${rows.map((r) => `<li><span class="cp-code">${esc(r.code)}</span><span class="cp-name">${esc(r.name)}</span>${line(r)}</li>`).join('')}</ul>
    </section>`;
  }

  function render(p) {
    const delta = p.course_count.after - p.course_count.before;
    const root = document.createElement('div');
    root.className = 'cp';
    root.innerHTML = `
      <div class="cp-tiles">
        ${tile(`${p.course_count.before} → ${p.course_count.after}`, 'Số học phần' + (delta ? ` (${delta > 0 ? '+' : ''}${delta})` : ''))}
        ${tile(p.credits_after, 'Tổng tín chỉ sau khi lưu')}
        ${tile(p.affected_students, 'Sinh viên bị ảnh hưởng', p.affected_students ? 'cp-tile--warn' : '')}
      </div>
      ${p.has_changes ? '' : '<p class="cp-empty">Danh sách học phần không đổi (có thể chỉ thay đổi cấu trúc nhóm tự chọn).</p>'}
      ${section('add', 'Thêm vào CTĐT', '+', p.added, (r) => `<span class="cp-tag">HK${esc(r.semester)}</span><span class="cp-tag">${kindText(r.kind)}</span>`)}
      ${section('remove', 'Bỏ khỏi CTĐT', '−', p.removed, (r) => `<span class="cp-tag">Đang ở HK${esc(r.semester)}</span>`)}
      ${section('change', 'Thay đổi', '↻', p.changed, (r) => `<span class="cp-tag cp-tag--wide">${r.changes.map(esc).join(' · ')}</span>`)}
      <div class="cp-impact ${p.affected_students ? 'cp-impact--warn' : 'cp-impact--ok'}">
        ${p.affected_students
          ? `<strong>${p.affected_students} sinh viên thuộc ${p.affected_classes.length} lớp đang theo CTĐT này</strong>
             <div class="cp-classes">${p.affected_classes.map((c) => `<span>${esc(c.academic_class)} <b>${c.student_count}</b></span>`).join('')}</div>
             <p>Kế hoạch học tập đã sinh trước đó cho các sinh viên này cần được sinh lại để khớp khung mới.</p>`
          : '<strong>Chưa có lớp hoặc sinh viên nào đang theo CTĐT này</strong><p>Thay đổi chỉ áp dụng cho các lớp được gán CTĐT sau này.</p>'}
      </div>
      <p class="cp-foot">Bản ontology hiện tại được sao lưu tự động. Có thể khôi phục tại mục “Phiên bản ontology”.</p>`;
    return root;
  }

  function confirm(preview) {
    return new Promise((resolve) => {
      let settled = false;
      const done = (v) => { if (!settled) { settled = true; resolve(v); } };
      const ctx = window.UIDialogs.open({
        title: 'Xem trước thay đổi', description: 'Kiểm tra lại trước khi ghi vào ontology.', body: render(preview), size: 'md',
        actions: [{ label: 'Hủy', variant: 'outline', onClick: () => done(false) },
                  { label: 'Xác nhận và lưu', variant: 'primary', onClick: () => done(true) }],
      });
      ctx.onDismiss = () => done(false);
    });
  }

  window.ChangePreview = { confirm };
})();
