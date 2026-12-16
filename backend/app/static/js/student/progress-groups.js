/** Tiến độ theo nhóm học phần trong CTĐT, cảnh báo môn nợ/bị chặn và việc cần làm tiếp. */
(() => {
  'use strict';
  const root = document.getElementById('groupProgress');
  if (!root) return;
  const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const PARTS = { I: 'Giáo dục tổng quát', II: 'Giáo dục chuyên nghiệp' };
  const state = (p) => (p >= 100 ? 'done' : p > 0 ? 'doing' : 'todo');
  const bar = (p, s) => `<div class="gp-bar" role="progressbar" aria-valuenow="${p}" aria-valuemin="0" aria-valuemax="100">
    <span class="gp-bar__fill gp-bar__fill--${s}" style="width:${Math.min(100, p)}%"></span></div>`;

  // "II.2 Ngành – Công nghệ phần mềm" → { part: "II", code: "II.2", name: "Ngành – Công nghệ phần mềm" }
  function parse(label) {
    const m = String(label || '').match(/^(([IVX]+)\.(\d+))\s+(.*)$/);
    return m ? { part: m[2], code: m[1], order: [m[2].length, +m[3]], name: m[4] } : { part: '', code: '', order: [9, 99], name: label };
  }

  function row(g) {
    const s = state(g.percent);
    const missing = g.total_courses - g.completed_courses;
    const list = g.pending_courses.length ? `<ul class="gp-missing" hidden>${g.pending_courses.map((c) => `
        <li class="${c.failed ? 'is-failed' : ''}"><code>${esc(c.code)}</code><span>${esc(c.name)}</span>
          <em>${c.credits} TC${c.failed ? ' · chưa đạt' : ''}</em></li>`).join('')}
        ${missing > g.pending_courses.length ? `<li class="gp-missing__more">… và ${missing - g.pending_courses.length} học phần khác</li>` : ''}</ul>` : '';
    const right = s === 'done'
      ? '<span class="gp-state gp-state--done">✓ Đã đủ</span>'
      : `<button type="button" class="gp-state gp-state--link" aria-expanded="false">Thiếu ${missing} HP<span class="gp-chev" aria-hidden="true"></span></button>`;
    return `<li class="gp-row gp-row--${s}">
      <div class="gp-row__main">
        <span class="gp-row__code">${esc(g.code)}</span>
        <span class="gp-row__name">${esc(g.name)}</span>
        <div class="gp-row__bar">${bar(g.percent, s)}</div>
        <span class="gp-row__tc"><b>${g.earned_credits}</b>/${g.total_credits} TC</span>
        ${right}
      </div>${list}
    </li>`;
  }

  function render(d) {
    if (!d.available) { root.innerHTML = `<p class="gp-muted">${esc(d.message || 'Chưa có dữ liệu tiến độ.')}</p>`; return; }
    const groups = d.groups.map((g) => ({ ...g, ...parse(g.label) }))
      .sort((a, b) => a.order[0] - b.order[0] || a.order[1] - b.order[1] || a.name.localeCompare(b.name, 'vi'));
    const parts = [];
    groups.forEach((g) => {
      const last = parts[parts.length - 1];
      if (last && last.part === g.part) last.items.push(g); else parts.push({ part: g.part, items: [g] });
    });
    const missingCourses = groups.reduce((n, g) => n + (g.total_courses - g.completed_courses), 0);
    const doneGroups = groups.filter((g) => g.percent >= 100).length;

    const electives = d.electives.length ? `<div class="gp-part"><div class="gp-part__head"><h4 class="gp-part__title">Học phần tự chọn</h4></div><ul class="gp-list">
      ${d.electives.map((e) => ({ ...e, ...parse(e.label) }))
        .sort((a, b) => a.order[0] - b.order[0] || a.order[1] - b.order[1] || a.name.localeCompare(b.name, 'vi')).map((e) => {
        const p = Math.round(100 * e.passed / e.required); const s = state(p);
        return `<li class="gp-row gp-row--${s}"><div class="gp-row__main">
          <span class="gp-row__code">${esc(e.code)}</span><span class="gp-row__name">${esc(e.name)}</span><div class="gp-row__bar">${bar(p, s)}</div>
          <span class="gp-row__tc"><b>${+e.passed.toFixed(1)}</b>/${+e.required.toFixed(1)} ${esc(e.unit_label === 'tín chỉ' ? 'TC' : e.unit_label)}</span>
          <span class="gp-state ${s === 'done' ? 'gp-state--done' : 'gp-state--muted'}">${s === 'done' ? '✓ Đã đủ' : `Thiếu ${+e.missing.toFixed(1)}`}</span></div></li>`;
      }).join('')}</ul></div>` : '';

    const alerts = [];
    d.blocking.forEach((b) => alerts.push(`<li><b>${esc(b.code)}</b> ${esc(b.name)} — đang chặn ${b.blocks.map((x) => esc(x.code)).join(', ')}</li>`));
    d.debts.filter((x) => !d.blocking.some((b) => b.code === x.code))
      .forEach((x) => alerts.push(`<li><b>${esc(x.code)}</b> ${esc(x.name)} — còn nợ ${x.credits} TC${x.elective ? ' (có thể thay bằng học phần tự chọn khác cùng nhóm)' : ''}</li>`));

    root.innerHTML = `
      ${d.source === 'catalog' ? '<p class="gp-note">Lớp của bạn chưa được gán CTĐT riêng nên tiến độ tính theo danh mục học phần chung; con số chỉ mang tính tham khảo.</p>' : ''}
      <div class="gp-summary">
        <div class="gp-ring" style="--p:${Math.min(100, d.total.percent)}">
          <svg viewBox="0 0 80 80" aria-hidden="true"><circle class="gp-ring__track" cx="40" cy="40" r="34"/><circle class="gp-ring__fill" cx="40" cy="40" r="34" pathLength="100"/></svg>
          <span class="gp-ring__pct">${d.total.percent}<small>%</small></span>
        </div>
        <div class="gp-summary__body">
          <div class="gp-summary__title"><span class="gp-summary__num">${d.total.earned_credits}</span><span class="gp-summary__of">/ ${d.total.required_credits} tín chỉ bắt buộc đã tích lũy</span></div>
          <div class="gp-tiles">
            <div class="gp-tile"><b>${doneGroups}<small>/${groups.length}</small></b><span>Nhóm đã đủ</span></div>
            <div class="gp-tile"><b>${missingCourses}</b><span>Học phần còn thiếu</span></div>
            <div class="gp-tile ${d.debts.length ? 'gp-tile--bad' : 'gp-tile--ok'}"><b>${d.debts.length}</b><span>Học phần nợ</span></div>
          </div>
        </div>
      </div>
      ${parts.map((p) => {
        const earned = p.items.reduce((n, g) => n + g.earned_credits, 0), total = p.items.reduce((n, g) => n + g.total_credits, 0);
        return `<div class="gp-part">
        <div class="gp-part__head"><h4 class="gp-part__title">${p.part ? `${esc(p.part)}. ${esc(PARTS[p.part] || '')}` : 'Khác'}</h4>
          <span class="gp-part__sum">${earned}/${total} TC</span></div>
        <ul class="gp-list">${p.items.map(row).join('')}</ul></div>`;
      }).join('')}
      ${electives}
      ${alerts.length ? `<div class="gp-box gp-box--bad"><h4>Cảnh báo môn nợ và chuỗi tiên quyết</h4><ul>${alerts.join('')}</ul></div>` : ''}
      <div class="gp-box"><h4>Việc cần làm tiếp theo</h4><ol>${d.next_steps.map((s) => `<li>${esc(s)}</li>`).join('')}</ol></div>`;
  }

  root.addEventListener('click', (event) => {
    const btn = event.target.closest('.gp-state--link');
    if (!btn) return;
    const list = btn.closest('.gp-row').querySelector('.gp-missing');
    if (!list) return;
    const open = btn.getAttribute('aria-expanded') !== 'true';
    btn.setAttribute('aria-expanded', String(open));
    list.hidden = !open;
  });

  fetch(`/api/students/${encodeURIComponent(root.dataset.studentId)}/progress`)
    .then((r) => r.json())
    .then((p) => (p.success ? render(p.data) : Promise.reject(new Error(p.error))))
    .catch(() => { root.innerHTML = '<p class="gp-muted">Không tải được tiến độ theo nhóm học phần.</p>'; });
})();
