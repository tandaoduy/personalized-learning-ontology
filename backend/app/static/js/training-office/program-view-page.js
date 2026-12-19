/** Trang chỉ xem khung CTĐT: cùng bảng với trang nhập khung nhưng không có thao tác sửa. */
(() => {
  'use strict';
  const page = document.querySelector('[data-program-view-page]');
  if (!page) return;
  const $ = (selector) => page.querySelector(selector);
  const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  function renderInfo(name, info) {
    const [year, month] = String(info.last_updated || '').split('-');
    const rows = [
      ['Đơn vị được giao quản lý', info.unit?.name], ['Ngành đào tạo', info.major_name],
      ['Tên chương trình', name], ['Tên chương trình (tiếng Anh)', info.name_en],
      ['Mã số ngành đào tạo', info.major_code], ['Trình độ đào tạo', info.level],
      ['Hình thức đào tạo', info.study_mode], ['Thời gian đào tạo', info.duration_years && `${info.duration_years} năm`],
      ['Ngôn ngữ đào tạo', info.language], ['Tên văn bằng sau tốt nghiệp', info.degree_name],
      ['Tên văn bằng (tiếng Anh)', info.degree_name_en], ['Thời gian cập nhật CTĐT', month && `${month}/${year}`],
      ['Chuyên ngành', (info.specializations || []).map((s) => s.name).join(', ')],
    ];
    $('[data-pv-info]').innerHTML = rows.map(([label, value]) => `<div><dt>${esc(label)}</dt>
      <dd>${value ? esc(value) : '<span class="pc-muted">Chưa có</span>'}</dd></div>`).join('');
  }

  /** CTĐT cũ chưa nhập khung riêng: không có khối kiến thức nên chỉ liệt kê theo học kỳ khuyến nghị chung. */
  function renderLegacy(detail) {
    $('[data-pv-overview-card]').hidden = true;
    const body = (detail.semesters || []).filter((s) => s.courses.length).map((s) => `
      <tr class="pc-t-block"><td colspan="3">${esc(s.title)}</td><td class="pc-t-num">${s.total_credits}</td><td></td></tr>
      ${[...s.courses].sort((a, b) => String(a.code).localeCompare(String(b.code), undefined, { numeric: true })).map((c, i) => `<tr class="pc-t-course"><td class="pc-t-tt">${i + 1}</td><td class="pc-t-code">${esc(c.code)}</td>
        <td class="pc-t-name">${esc(c.name)}</td><td class="pc-t-num">${c.credits}</td>
        <td class="pc-t-rel">${esc((c.prerequisites || []).join(', '))}</td></tr>`).join('')}`).join('');
    $('[data-pc-structure]').innerHTML = `<p class="pv-note">CTĐT này chưa nhập khung riêng theo khối kiến thức.
        Danh sách dưới đây lấy theo học kỳ khuyến nghị chung của học phần.</p>
      <div class="pc-t-wrap"><table class="pc-t" data-pagination="off">
        <thead><tr><th>TT</th><th>Mã HP</th><th>Tên học phần</th><th>Số TC</th><th>HP tiên quyết</th></tr></thead>
        <tbody>${body}</tbody></table></div>`;
  }

  /** Sinh viên và cố vấn: khung CTĐT nhúng sẵn trong trang (họ không có quyền gọi API Phòng Đào tạo). */
  const embedded = $('[data-pv-data]');
  async function fetchDetail() {
    if (embedded) return JSON.parse(embedded.textContent);
    const res = await fetch(`/api/training-office/programs/${encodeURIComponent(page.dataset.programId)}`);
    const payload = await res.json();
    if (!res.ok || !payload.success) throw new Error(payload.error || 'Không thể xử lý yêu cầu.');
    return payload.data;
  }

  async function load() {
    const detail = await fetchDetail();
    const info = detail.info || {};
    renderInfo(detail.name, info);
    const classesBox = $('[data-pv-classes]');
    if (classesBox) classesBox.innerHTML = (detail.classes || []).map((c) => `<span class="pv-class">${esc(c.name || c.code)}</span>`).join('')
      || '<span class="pc-muted">Chưa có lớp nào được gán chương trình này.</span>';
    if (!detail.has_own_curriculum) { renderLegacy(detail); return; }
    const courses = (detail.semesters || []).flatMap((sem) => (sem.courses || []).map((c) => ({ ...c, semester: sem.semester })));
    await window.ProgramCourseEditor.mount(page,
      courses,
      detail.sections || [],
      { block_options: detail.block_options, specialization_options: detail.specialization_options,
        semester_limit: info.semester_limit, readonly: true, catalog: embedded ? courses : null });
  }

  load().catch((err) => {
    $('[data-pv-body]').hidden = true;
    $('[data-pc-error]').textContent = 'Không tải được CTĐT: ' + err.message;
  });
})();
