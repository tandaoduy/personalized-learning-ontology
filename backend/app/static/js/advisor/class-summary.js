/** Bảng tổng hợp sinh viên theo lớp cho cố vấn: ưu tiên sinh viên cần tư vấn, xuất CSV, mở báo cáo từng em. */
(() => {
  'use strict';
  const root = document.getElementById('classSummary');
  const select = document.getElementById('csClass');
  if (!root || !select) return;
  const body = document.getElementById('csBody');
  const count = document.getElementById('csCount');
  const exportLink = document.getElementById('csExport');
  const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  let rows = [];

  // Lý do đã thể hiện ở cột Tiến độ thì không lặp lại; phần còn lại tô màu theo loại.
  const kind = (x) => (/^Nợ/.test(x) ? 'debt' : /tiên quyết/i.test(x) ? 'prereq' : /^GPA/.test(x) ? 'gpa' : 'gap');
  const gpaTone = (g) => (g <= 0 ? '' : g < 5 ? 'cs-bad' : g < 6.5 ? 'cs-warn' : '');
  const msg = (text) => `<tr><td colspan="9" class="cs-msg">${esc(text)}</td></tr>`;

  function draw() {
    const shown = rows;
    const need = rows.filter((r) => r.needs_advice).length;
    const pct = rows.length ? Math.round(100 * need / rows.length) : 0;
    count.innerHTML = `<span><b>${need}</b>/${rows.length} sinh viên cần tư vấn</span>
      <span class="cs-count__bar"><span style="width:${pct}%"></span></span>`;
    body.innerHTML = shown.length ? shown.map((r, i) => {
      const reasons = r.reasons.filter((x) => !/tiến độ/i.test(x));
      return `<tr class="cs-row cs-row--${esc(r.status)}">
      <td class="cs-num cs-dim">${i + 1}</td>
      <td><div class="cs-student"><strong>${esc(r.name)}</strong><span>${esc(r.student_id)}</span></div></td>
      <td class="cs-num">${esc(r.current_semester)}</td>
      <td class="cs-num ${r.gpa > 0 ? gpaTone(r.gpa) : 'cs-dim'}">${r.gpa > 0 ? r.gpa.toFixed(2) : '—'}</td>
      <td class="cs-num">${esc(r.credits)}</td>
      <td class="cs-num ${r.failed_count ? 'cs-bad' : 'cs-dim'}">${r.failed_count}</td>
      <td><span class="cs-status cs-status--${esc(r.status)}">${esc(r.status_label)}</span></td>
      <td><div class="cs-chips">${reasons.map((x) => `<span class="cs-chip cs-chip--${kind(x)}">${esc(x)}</span>`).join('') || '<span class="cs-dim">—</span>'}</div></td>
      <td class="cs-actions"><a class="cs-btn cs-btn--primary" href="/advisor/scenarios?id=${encodeURIComponent(r.student_id)}">Sinh kế hoạch</a>
        <a class="cs-btn" href="/advisor/student-report/${encodeURIComponent(r.student_id)}" target="_blank" rel="noopener">Báo cáo</a></td></tr>`;
    }).join('') : msg('Lớp chưa có sinh viên.');
  }

  async function load() {
    body.innerHTML = msg('Đang tải...');
    exportLink.href = `/api/advisor/class-summary.xlsx?class=${encodeURIComponent(select.value)}`;
    try {
      const res = await fetch(`/api/advisor/class-summary?class=${encodeURIComponent(select.value)}`);
      const payload = await res.json();
      if (!res.ok || !payload.success) throw new Error(payload.error);
      rows = payload.data; draw();
    } catch (err) { body.innerHTML = msg(err.message || 'Không tải được dữ liệu.'); }
  }
  select.addEventListener('change', load);
  load();
})();
