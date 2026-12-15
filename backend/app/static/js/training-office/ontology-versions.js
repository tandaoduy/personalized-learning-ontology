/** Danh sách phiên bản ontology và khôi phục về một mốc sao lưu. */
(() => {
  'use strict';
  const page = document.querySelector('[data-ontology-versions]');
  if (!page) return;
  const body = page.querySelector('[data-versions-body]');
  const toast = (text, type = 'success') => window.UIComponents.showAlert(text, { type, duration: type === 'error' ? 8000 : 3500 });
  const ACTIONS = {
    program_courses_updated: 'Sửa khung học phần CTĐT', program_created: 'Tạo CTĐT', program_updated: 'Sửa thông tin CTĐT',
    program_deleted: 'Xóa CTĐT', program_archived: 'Lưu trữ CTĐT', program_restored: 'Khôi phục CTĐT',
    program_applied_to_class: 'Gán CTĐT cho lớp', course_created: 'Tạo học phần', course_updated: 'Sửa học phần',
    course_deleted: 'Xóa học phần', course_archived: 'Lưu trữ học phần', course_restored: 'Khôi phục học phần',
    prerequisite_added: 'Thêm tiên quyết', prerequisite_removed: 'Bỏ tiên quyết', corequisite_added: 'Thêm song hành', corequisite_removed: 'Bỏ song hành', ontology_restored: 'Khôi phục phiên bản ontology',
  };
  const ERRORS = { VERSION_NOT_FOUND: 'Không tìm thấy bản sao lưu này.', VERSION_CORRUPTED: 'Bản sao lưu bị hỏng, không thể khôi phục.' };
  const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const fmt = (iso) => new Date(iso).toLocaleString('vi-VN');
  const size = (n) => n > 1048576 ? (n / 1048576).toFixed(1) + ' MB' : Math.round(n / 1024) + ' KB';

  async function load() {
    const res = await fetch('/api/training-office/ontology-versions');
    const payload = await res.json();
    if (!res.ok || !payload.success) { body.innerHTML = '<tr><td colspan="5" class="to-loading">Không tải được danh sách phiên bản.</td></tr>'; return; }
    if (!payload.data.length) { body.innerHTML = '<tr><td colspan="5" class="to-loading">Chưa có bản sao lưu nào (chưa có thay đổi ontology nào qua hệ thống).</td></tr>'; return; }
    body.innerHTML = payload.data.map((v) => `<tr>
      <td>${esc(fmt(v.at))}</td>
      <td>${esc(ACTIONS[v.action] || v.action)}${v.detail?.program_id ? ` · <b>${esc(v.detail.program_id)}</b>` : ''}${v.detail?.course_code ? ` · <b>${esc(v.detail.course_code)}</b>` : ''}</td>
      <td>${esc(v.actor || '—')}</td><td>${esc(size(v.size_bytes))}</td>
      <td>${v.is_current ? '<span class="to-badge to-badge--green">Giống bản hiện tại</span>'
        : `<button type="button" class="to-button to-button--ghost" data-restore="${esc(v.version_id)}" data-label="${esc(fmt(v.at))}">Khôi phục</button>`}</td></tr>`).join('');
  }

  body.addEventListener('click', async (event) => {
    const btn = event.target.closest('[data-restore]');
    if (!btn) return;
    const ok = await window.UIDialogs.confirm({
      title: 'Khôi phục phiên bản ontology', danger: true, confirmLabel: 'Khôi phục',
      message: `Ontology sẽ trở về trạng thái trước thao tác lúc ${btn.dataset.label}. Mọi thay đổi sau thời điểm đó sẽ bị thay thế (bản hiện tại vẫn được sao lưu). Dữ liệu sinh viên không bị đổi. Tiếp tục?`,
    });
    if (!ok) return;
    btn.disabled = true;
    try {
      const res = await fetch(`/api/training-office/ontology-versions/${encodeURIComponent(btn.dataset.restore)}/restore`, { method: 'POST' });
      const payload = await res.json();
      if (!res.ok || !payload.success) throw new Error(ERRORS[payload.error] || payload.error || 'Không thể khôi phục.');
      toast('Đã khôi phục ontology. Hệ thống đang nạp lại dữ liệu.');
      await load();
    } catch (err) { toast(err.message, 'error'); btn.disabled = false; }
  });

  load();
})();
