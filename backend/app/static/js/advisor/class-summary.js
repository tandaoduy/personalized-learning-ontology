/** Bảng tổng hợp sinh viên theo lớp cho cố vấn: ưu tiên sinh viên cần tư vấn, xuất CSV, mở báo cáo từng em. */
(() => {
  'use strict';
  const root = document.getElementById('classSummary');
  const select = document.getElementById('csClass');
  if (!root || !select) return;
  const body = document.getElementById('csBody');
  const onlyAdvice = document.getElementById('csOnlyAdvice');
  const count = document.getElementById('csCount');
  const exportLink = document.getElementById('csExport');
  const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  let rows = [];

  function draw() {
    const shown = onlyAdvice.checked ? rows.filter((r) => r.needs_advice) : rows;
    count.textContent = `${rows.filter((r) => r.needs_advice).length}/${rows.length} sinh viên cần tư vấn`;
    body.innerHTML = shown.length ? shown.map((r) => `<tr>
      <td>${esc(r.student_id)}</td><td>${esc(r.name)}</td><td>${esc(r.current_semester)}</td><td>${r.gpa.toFixed(2)}</td>
      <td>${esc(r.credits)}</td><td>${r.failed_count}</td>
      <td><span class="cs-status cs-status--${esc(r.status)}">${esc(r.status_label)}</span></td>
      <td>${r.reasons.map((x) => `<span class="cs-chip">${esc(x)}</span>`).join('') || '—'}</td>
      <td class="cs-actions"><a href="/advisor/scenarios?id=${encodeURIComponent(r.student_id)}">Sinh kế hoạch</a>
        <a href="/advisor/student-report/${encodeURIComponent(r.student_id)}" target="_blank" rel="noopener">Báo cáo</a></td></tr>`).join('')
      : '<tr><td colspan="9">Không có sinh viên nào.</td></tr>';
  }

  async function load() {
    body.innerHTML = '<tr><td colspan="9">Đang tải...</td></tr>';
    exportLink.href = `/api/advisor/class-summary.csv?class=${encodeURIComponent(select.value)}`;
    try {
      const res = await fetch(`/api/advisor/class-summary?class=${encodeURIComponent(select.value)}`);
      const payload = await res.json();
      if (!res.ok || !payload.success) throw new Error(payload.error);
      rows = payload.data; draw();
    } catch (err) { body.innerHTML = `<tr><td colspan="9">${esc(err.message || 'Không tải được dữ liệu.')}</td></tr>`; }
  }
  select.addEventListener('change', load);
  onlyAdvice.addEventListener('change', draw);
  load();
})();
