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
  const toast = (text, type = 'success') => {
    if (window.UIDialogs?.alert && type === 'error') return window.UIDialogs.alert(String(text || 'Không thể xử lý yêu cầu.'), 'Không lưu được');
    const el = document.createElement('div');
    el.className = `pce-toast pce-toast--${type}`;
    el.textContent = text;
    document.body.appendChild(el);
    setTimeout(() => el.remove(), 3500);
  };
  const currentInfo = () => JSON.stringify(infoForm().collect(infoRoot));
  const infoDirty = () => Boolean(savedInfo) && currentInfo() !== savedInfo;
  const isDirty = () => Boolean(editor()?.isDirty()) || infoDirty();
  const refreshDirty = () => { dirtyBadge.hidden = !isDirty(); };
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

  let saving = false;   // nút Lưu, Ctrl+S và "Xác nhận & lưu" không gửi chồng nhau
  async function save() {
    if (saving) return;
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
      }
      if (editor().isDirty()) {
        await request(`${api}/courses`, { method: 'PUT',
          body: JSON.stringify({ courses: editor().collect(), sections: editor().collectSections() }) });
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
  root.addEventListener('pc:save', save);
  document.addEventListener('keydown', (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 's') { e.preventDefault(); save(); }
  });
  window.addEventListener('beforeunload', (e) => { if (isDirty()) { e.preventDefault(); e.returnValue = ''; } });

  load().catch((err) => toast('Không tải được CTĐT: ' + err.message, 'error'));
})();
