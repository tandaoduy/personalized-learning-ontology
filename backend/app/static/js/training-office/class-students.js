(() => {
  'use strict';
  const root = document.querySelector('[data-class-students]');
  if (!root) return;

  const UNASSIGNED = 'Chưa xếp lớp';
  const $ = (selector) => root.querySelector(selector);
  const esc = (value) => String(value ?? '').replace(/[&<>"']/g, (ch) => (
    { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]));
  const canAssign = root.dataset.canAssign === '1';
  const state = { students: [], selected: new Set() };

  async function api(path, options = {}) {
    const response = await fetch('/api/training-office' + path, {
      headers: { 'Content-Type': 'application/json' }, ...options });
    const payload = await response.json();
    if (!response.ok || !payload.success) throw new Error(payload.error || 'Không thể xử lý yêu cầu.');
    return payload.data;
  }

  const ERRORS = {
    INVALID_CLASS_CODE: 'Mã lớp không hợp lệ (2–32 ký tự chữ, số, dấu . _ - hoặc khoảng trắng).',
    STUDENT_IDS_REQUIRED: 'Hãy chọn ít nhất một sinh viên.',
  };
  const explain = (err) => ERRORS[err.message] || (err.message.startsWith('STUDENT_NOT_FOUND') ? 'Không tìm thấy sinh viên: ' + err.message.split(':')[1] : err.message);

  function visible() {
    const query = $('[data-cs-search]').value.trim().toLowerCase();
    const filter = $('[data-cs-filter]').value;
    return state.students.filter((s) =>
      (!filter || s.academic_class === filter) &&
      (!query || s.student_id.toLowerCase().includes(query) || String(s.name).toLowerCase().includes(query)));
  }

  function render() {
    const rows = visible();
    const cols = canAssign ? 8 : 7;
    $('[data-cs-rows]').innerHTML = rows.map((s, i) => `
      <tr>
        <td class="col-stt">${i + 1}</td>
        ${canAssign ? `<td><input type="checkbox" data-cs-pick="${esc(s.student_id)}" ${state.selected.has(s.student_id) ? 'checked' : ''}></td>` : ''}
        <td>${esc(s.student_id)}</td><td>${esc(s.name)}</td><td>${esc(s.year_admitted)}</td>
        <td>${esc(s.current_semester)}</td>
        <td><span class="ui-badge ${s.academic_class === UNASSIGNED ? 'ui-badge--warning' : 'ui-badge--primary'}">${esc(s.academic_class)}</span></td>
        <td class="ui-table__actions"><button type="button" class="toh-iconbtn toh-iconbtn--primary" data-cs-grades-of="${esc(s.student_id)}" title="Xem bảng điểm" aria-label="Xem bảng điểm ${esc(s.student_id)}"><i data-lucide="file-text"></i></button></td>
      </tr>`).join('') || `<tr><td colspan="${cols}" class="ui-table__empty">Không có sinh viên phù hợp.</td></tr>`;
    const unassigned = state.students.filter((s) => s.academic_class === UNASSIGNED).length;
    $('[data-cs-summary]').textContent = `${state.students.length} sinh viên · ${unassigned} chưa xếp lớp` +
      (canAssign ? ` · đã chọn ${state.selected.size}` : '') + ` · hiển thị ${rows.length}`;
    if (canAssign) $('[data-cs-all]').checked = rows.length > 0 && rows.every((s) => state.selected.has(s.student_id));
    if (window.lucide?.createIcons) window.lucide.createIcons();
  }

  function fillClasses() {
    const classes = [...new Set(state.students.map((s) => s.academic_class))].sort();
    const current = $('[data-cs-filter]').value;
    $('[data-cs-filter]').innerHTML = '<option value="">Tất cả lớp</option>' +
      classes.map((c) => `<option value="${esc(c)}">${esc(c)}</option>`).join('');
    $('[data-cs-filter]').value = classes.includes(current) ? current : '';
    const list = root.querySelector('#cs-class-list');
    if (list) list.innerHTML =
      classes.filter((c) => c !== UNASSIGNED).map((c) => `<option value="${esc(c)}"></option>`).join('');
  }

  async function load() {
    state.students = await api('/students');
    state.selected = new Set([...state.selected].filter((id) => state.students.some((s) => s.student_id === id)));
    fillClasses();
    render();
  }

  async function submit(academicClass) {
    const ids = [...state.selected];
    if (!ids.length) { window.UIDialogs.alert(ERRORS.STUDENT_IDS_REQUIRED); return; }
    if (academicClass && academicClass === UNASSIGNED) academicClass = '';
    const label = academicClass || UNASSIGNED;
    if (!await window.UIDialogs.confirm({ title: 'Xác nhận xếp lớp', confirmLabel: 'Xác nhận', message: `Chuyển ${ids.length} sinh viên sang lớp "${label}"?` })) return;
    try {
      await api('/students/academic-class', { method: 'PUT', body: JSON.stringify({ academic_class: academicClass, student_ids: ids }) });
      state.selected.clear();
      await load();
    } catch (err) { window.UIDialogs.alert(explain(err)); }
  }

  $('[data-cs-search]').addEventListener('input', render);
  $('[data-cs-filter]').addEventListener('change', render);
  if (canAssign) {
    $('[data-cs-all]').addEventListener('change', (event) => {
      visible().forEach((s) => (event.target.checked ? state.selected.add(s.student_id) : state.selected.delete(s.student_id)));
      render();
    });
    $('[data-cs-rows]').addEventListener('change', (event) => {
      const id = event.target.dataset.csPick;
      if (!id) return;
      event.target.checked ? state.selected.add(id) : state.selected.delete(id);
      render();
    });
    $('[data-cs-assign]').addEventListener('click', () => {
      const target = $('[data-cs-target]').value.trim();
      if (!target) { window.UIDialogs.alert('Hãy nhập hoặc chọn lớp đích.'); return; }
      submit(target);
    });
    $('[data-cs-unassign]').addEventListener('click', () => submit(''));
  }

  // ---- Bảng điểm (chỉ đọc), dùng modal component
  $('[data-cs-rows]').addEventListener('click', async (event) => {
    const button = event.target.closest('[data-cs-grades-of]');
    if (!button) return;
    try {
      const d = await api('/students/' + encodeURIComponent(button.dataset.csGradesOf));
      const meta = [['Lớp', d.academic_class], ['Chuyên ngành', d.specialization || d.major], ['Học kỳ hiện tại', d.current_semester],
                    ['GPA tích lũy', d.gpa], ['Tín chỉ tích lũy', d.credits]];
      const body = document.createElement('div');
      body.innerHTML = `<dl class="toh-cred toh-cred--row">${meta.map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(v ?? '—')}</dd></div>`).join('')}</dl>
        <div class="ui-table-wrap" style="max-height:46vh;overflow:auto"><table class="ui-table" data-pagination="off" style="min-width:0">
        <thead><tr><th class="col-stt">STT</th><th>Mã HP</th><th>Tên học phần</th><th>Năm học</th><th>Điểm</th><th>Kết quả</th></tr></thead><tbody>${[...d.grades].sort((a, b) => String(a.course_code).localeCompare(String(b.course_code), undefined, { numeric: true })).map((g, i) => `<tr><td class="col-stt">${i + 1}</td><td>${esc(g.course_code)}</td><td>${esc(g.course_name)}</td>
        <td>${esc(g.academic_year || '')}</td><td>${g.grade_specified === false ? '—' : esc(g.grade)}</td>
        <td><span class="ui-badge ${g.status === 'Đạt' ? 'ui-badge--success' : g.status === 'Miễn' ? 'ui-badge--neutral' : 'ui-badge--danger'}">${esc(g.status || '')}</span></td></tr>`).join('')
        || '<tr><td colspan="6" class="ui-table__empty">Chưa có điểm.</td></tr>'}</tbody></table></div>`;
      window.UIDialogs.open({ title: `Bảng điểm · ${d.name} (${d.student_id})`, body, size: 'lg', actions: [{ label: 'Đóng' }] });
    } catch (err) { window.UIDialogs.alert(explain(err)); }
  });

  load().catch((err) => { $('[data-cs-summary]').textContent = explain(err); });
})();
