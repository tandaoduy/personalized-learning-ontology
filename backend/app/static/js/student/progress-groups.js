/** Biểu đồ tiến độ theo nhóm học phần trong CTĐT, cảnh báo môn nợ/bị chặn và việc cần làm tiếp. */
(() => {
  'use strict';
  const root = document.getElementById('groupProgress');
  if (!root) return;
  const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const bar = (percent, tone) => `<div class="gp-bar" role="progressbar" aria-valuenow="${percent}" aria-valuemin="0" aria-valuemax="100"><span class="gp-bar__fill gp-bar__fill--${tone}" style="width:${percent}%"></span></div>`;
  const tone = (p) => (p >= 80 ? 'good' : p >= 40 ? 'mid' : 'low');

  function render(d) {
    if (!d.available) { root.innerHTML = `<p class="gp-muted">${esc(d.message || 'Chưa có dữ liệu tiến độ.')}</p>`; return; }
    const groups = d.groups.map((g) => `
      <div class="gp-row">
        <div class="gp-row__head"><strong>${esc(g.label)}</strong>
          <span>${g.earned_credits}/${g.total_credits} tín chỉ · ${g.percent}%</span></div>
        ${bar(g.percent, tone(g.percent))}
        ${g.pending_courses.length ? `<details class="gp-more"><summary>Còn thiếu ${g.total_courses - g.completed_courses} học phần</summary>
          <ul>${g.pending_courses.map((c) => `<li class="${c.failed ? 'gp-bad' : ''}">${esc(c.code)} · ${esc(c.name)} (${c.credits} TC)${c.failed ? ' — chưa đạt' : ''}</li>`).join('')}</ul></details>` : ''}
      </div>`).join('');
    const electives = d.electives.length ? `<h4 class="gp-sub">Học phần tự chọn</h4>` + d.electives.map((e) => {
      const p = Math.round(100 * e.passed / e.required);
      return `<div class="gp-row"><div class="gp-row__head"><strong>${esc(e.label)}</strong><span>${+e.passed.toFixed(1)}/${+e.required.toFixed(1)} ${esc(e.unit_label)}</span></div>${bar(p, tone(p))}</div>`;
    }).join('') : '';
    const alerts = [];
    d.blocking.forEach((b) => alerts.push(`<li><b>${esc(b.code)} · ${esc(b.name)}</b> đang chặn: ${b.blocks.map((x) => esc(x.code)).join(', ')}</li>`));
    const debts = d.debts.filter((x) => !d.blocking.some((b) => b.code === x.code));
    debts.forEach((x) => alerts.push(`<li><b>${esc(x.code)} · ${esc(x.name)}</b> còn nợ (${x.credits} TC)${x.elective ? ', có thể thay bằng học phần tự chọn khác cùng nhóm' : ''}</li>`));
    root.innerHTML = `
      ${d.source === 'catalog' ? '<p class="gp-muted">Lớp của bạn chưa được gán CTĐT riêng nên tiến độ tính theo danh mục học phần chung; con số chỉ mang tính tham khảo.</p>' : ''}
      <div class="gp-total"><strong>${d.total.earned_credits}/${d.total.required_credits}</strong> tín chỉ bắt buộc đã hoàn thành (${d.total.percent}%)</div>
      ${groups}${electives}
      ${alerts.length ? `<div class="gp-alert"><h4 class="gp-sub">Cảnh báo môn nợ và chuỗi tiên quyết</h4><ul>${alerts.join('')}</ul></div>` : '<p class="gp-ok">Không có học phần nợ hay bị chặn.</p>'}
      <div class="gp-steps"><h4 class="gp-sub">Việc cần làm tiếp theo</h4><ol>${d.next_steps.map((s) => `<li>${esc(s)}</li>`).join('')}</ol></div>`;
  }

  fetch(`/api/students/${encodeURIComponent(root.dataset.studentId)}/progress`)
    .then((r) => r.json())
    .then((p) => (p.success ? render(p.data) : Promise.reject(new Error(p.error))))
    .catch(() => { root.innerHTML = '<p class="gp-muted">Không tải được tiến độ theo nhóm học phần.</p>'; });
})();
