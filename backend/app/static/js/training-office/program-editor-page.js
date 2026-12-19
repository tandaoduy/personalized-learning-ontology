/** Trang riêng nhập khung CTĐT: thông tin chung (mục I của văn bản CTĐT) + khung học phần. */
(() => {
  'use strict';
  const page = document.querySelector('[data-program-editor-page]');
  if (!page) return;
  const programId = page.dataset.programId;
  const api = `/api/training-office/programs/${encodeURIComponent(programId)}`;
  const root = page.querySelector('[data-program-courses]');
  const infoRoot = page.querySelector('[data-program-info]');
  const infoCard = page.querySelector('[data-pce-info-card]');
  const saveBtn = page.querySelector('[data-pce-save]');
  const dirtyBadge = page.querySelector('[data-pce-dirty]');
  const editor = () => window.ProgramCourseEditor;
  const infoForm = () => window.ProgramInfoForm;
  let savedInfo = '';   // JSON của thông tin chung đã lưu, để biết có thay đổi hay không

  async function request(url, options = {}) {
    const res = await fetch(url, { headers: { 'Content-Type': 'application/json' }, ...options });
    const payload = await res.json();
    if (!res.ok || !payload.success) throw new Error(payload.error || 'Không thể xử lý yêu cầu.');
    return payload.data;
  }
  // Thông báo chung của hệ thống ở góc trên bên phải; lỗi để lâu hơn cho kịp đọc.
  const toast = (text, type = 'success') => window.UIComponents.showAlert(
    String(text || 'Không thể xử lý yêu cầu.'), { type, duration: type === 'error' ? 8000 : 3500 });
  const currentInfo = () => JSON.stringify(infoForm().collect(infoRoot));
  const infoDirty = () => Boolean(savedInfo) && currentInfo() !== savedInfo;
  const isDirty = () => Boolean(editor()?.isDirty()) || infoDirty();
  // Nút Lưu và nhãn "Có thay đổi chưa lưu" chỉ hiện khi có thay đổi.
  const showDirty = (dirty) => { dirtyBadge.hidden = !dirty; saveBtn.hidden = !dirty; };
  const refreshDirty = () => showDirty(isDirty());
  const syncSpecs = () => editor()?.setSpecializations?.(infoForm().selectedSpecializations(infoRoot));

  function renderMeta(name, info) {
    page.querySelector('[data-pce-title]').textContent = name;
    const parts = [
      info.major_name && `Ngành ${info.major_name}${info.major_code ? ` (${info.major_code})` : ''}`,
      info.level, info.study_mode, info.duration_years && `${info.duration_years} năm`,
    ].filter(Boolean);
    page.querySelector('[data-pce-meta]').textContent = parts.length ? ' · ' + parts.join(' · ') : '';
    const complete = info.unit_id && info.major_id && info.major_code && info.degree_name && info.last_updated;
    const [y, m] = String(info.last_updated || '').split('-');
    page.querySelector('[data-pce-info-summary]').textContent = complete
      ? `${info.unit?.name || ''} · ${info.degree_name} · cập nhật ${m}/${y}`
      : 'Chưa đủ thông tin: hãy bổ sung các mục có dấu *';
    if (!complete) infoCard.open = true;   // CTĐT cũ chưa có thông tin chung: mở sẵn để bổ sung
  }

  async function load() {
    const detail = await request(api);
    const info = detail.info || {};
    await infoForm().mount(infoRoot, { ...info, name: detail.name });
    savedInfo = currentInfo();
    renderMeta(detail.name, info);
    await editor().mount(root,
      (detail.semesters || []).flatMap((sem) => (sem.courses || []).map((c) => ({ ...c, semester: sem.semester }))),
      detail.sections || [],
      { block_options: detail.block_options, specialization_options: detail.specialization_options,
        semester_limit: info.semester_limit });
    refreshDirty();
  }

  let saving = false;   // nút Lưu và Ctrl+S không gửi chồng nhau
  async function save() {
    if (saving) return;
    // Ctrl+S khi đang gõ ô X: rời ô để ghi nhận giá trị trước khi lưu.
    if (document.activeElement?.matches('[data-pc-x]')) document.activeElement.blur();
    if (!isDirty()) return;
    if (infoDirty()) {
      const invalid = infoForm().validate(infoRoot);
      if (invalid) { infoCard.open = true; toast(invalid, 'error'); return; }
    }
    saving = true;
    saveBtn.disabled = true;
    try {
      if (infoDirty()) {
        const { name, info } = infoForm().collect(infoRoot);
        await request(api, { method: 'PUT', body: JSON.stringify({ name, info }) });
        infoForm().forgetOptions();
        if (editor().isDirty()) {
          // Phần học phần lưu riêng và có thể lỗi: nạp lại form để lần lưu sau không gửi lại ngành/chuyên ngành mới.
          const detail = await request(api);
          await infoForm().mount(infoRoot, { ...detail.info, name: detail.name });
          savedInfo = currentInfo();
        }
      }
      if (editor().isDirty()) {
        const body = JSON.stringify({ courses: editor().collect(), sections: editor().collectSections() });
        // Kiểm tra (trùng mã, tiên quyết vòng...) và cho xem tác động trước khi ghi vào ontology.
        const preview = await request(`${api}/courses/preview`, { method: 'POST', body });
        if (!(await window.ChangePreview.confirm(preview))) return;
        await request(`${api}/courses`, { method: 'PUT', body });
      }
      await load();
      toast('Đã lưu CTĐT vào ontology.');
    } catch (err) {
      const infoText = infoForm().explain(err.message, infoRoot);
      if (infoText) infoCard.open = true;
      toast(infoText || editor().explain(err.message), 'error');
    } finally {
      saving = false;
      saveBtn.disabled = false;
    }
  }

  saveBtn.addEventListener('click', save);
  infoRoot.addEventListener('input', () => { refreshDirty(); syncSpecs(); });
  infoRoot.addEventListener('change', () => { refreshDirty(); syncSpecs(); });
  root.addEventListener('pc:change', refreshDirty);
  // Ô X chỉ ghi nhận khi rời ô: hiện nút Lưu ngay lúc gõ, rời ô thì xét lại theo thay đổi thật.
  root.addEventListener('input', (e) => { if (e.target.matches('[data-pc-x]')) showDirty(true); });
  root.addEventListener('focusout', (e) => { if (e.target.matches('[data-pc-x]')) refreshDirty(); });
  document.addEventListener('keydown', (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 's') { e.preventDefault(); save(); }
  });
  window.addEventListener('beforeunload', (e) => { if (isDirty()) { e.preventDefault(); e.returnValue = ''; } });

  load().catch((err) => toast('Không tải được CTĐT: ' + err.message, 'error'));
})();
