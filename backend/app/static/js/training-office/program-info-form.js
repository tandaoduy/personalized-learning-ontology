/**
 * Form "Thông tin chung về chương trình" (mục I của văn bản CTĐT), dùng cho modal tạo CTĐT
 * và trang khung CTĐT: đơn vị quản lý, ngành, tên (Việt/Anh), mã ngành, trình độ, hình thức,
 * thời gian đào tạo, ngôn ngữ, văn bằng (Việt/Anh), thời gian cập nhật.
 * Lựa chọn lấy từ ontology qua /api/training-office/program-form-options.
 */
(() => {
  'use strict';
  const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const LABELS = {
    unit_id: 'Đơn vị được giao quản lý', major_id: 'Ngành đào tạo', name: 'Tên chương trình', name_en: 'Tên chương trình (tiếng Anh)',
    major_code: 'Mã số ngành đào tạo', level: 'Trình độ đào tạo', study_mode: 'Hình thức đào tạo',
    duration_years: 'Thời gian đào tạo', language: 'Ngôn ngữ đào tạo', degree_name: 'Tên văn bằng sau tốt nghiệp',
    degree_name_en: 'Tên văn bằng (tiếng Anh)', last_updated: 'Thời gian cập nhật CTĐT',
    specializations: 'Chuyên ngành của CTĐT', new_major_name: 'Tên ngành mới', new_major_id: 'Mã viết tắt của ngành',
  };
  const HINTS = {
    unit_id: 'Chỉ chọn khoa / trường (không chọn bộ môn, khoa trực thuộc trường hay trung tâm).',
    major_code: 'Mã ngành gồm 6–8 chữ số, ví dụ 7480201.',
    duration_years: 'Từ 1 đến 6 năm, bước 0,5 năm (mỗi năm 2 học kỳ).',
    last_updated: 'Chọn tháng/năm.',
    new_major_name: 'Ngành mới được lưu vào ontology cùng lúc với CTĐT.',
    new_major_id: 'Gồm 2–20 chữ in hoa hoặc số, bắt đầu bằng chữ, ví dụ KTPM.',
  };
  const NEW_MAJOR = '__new__';   // lựa chọn "Thêm ngành mới" trong ô Ngành đào tạo
  const SHORT_ID = /^[A-Z][A-Z0-9_]{1,19}$/;
  const fold = (v) => String(v || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/đ/gi, 'd');
  /** Gợi ý mã chuyên ngành từ chữ cái đầu của tên: "An toàn thông tin" -> ATTT. */
  const initials = (name) => fold(name).split(/[^A-Za-z0-9]+/).filter(Boolean).map((w) => w[0]).join('').toUpperCase().slice(0, 20);
  const thisMonth = () => new Date().toISOString().slice(0, 7);
  const DEFAULTS = { level: 'Đại học', study_mode: 'Chính quy', duration_years: 4, language: 'Tiếng Việt' };

  let optionsPromise = null;
  function loadOptions() {
    if (!optionsPromise) {
      optionsPromise = fetch('/api/training-office/program-form-options', { headers: { 'Content-Type': 'application/json' } })
        .then(async (r) => {
          const p = await r.json().catch(() => null);
          if (r.status === 404 || !p) throw new Error('Máy chủ chưa có chức năng này. Hãy khởi động lại máy chủ (python run_app.py) rồi tải lại trang.');
          if (!r.ok || !p.success) throw new Error(p.error || 'Không tải được danh mục cho form CTĐT.');
          if (!Array.isArray(p.data?.units)) throw new Error('Dữ liệu danh mục đơn vị không đúng định dạng. Hãy khởi động lại máy chủ rồi tải lại trang.');
          return p.data;
        })
        .catch((err) => { optionsPromise = null; throw err; });
    }
    return optionsPromise;
  }

  const field = (key, control, { wide = false, required = false, hidden = false } = {}) => `
    <label class="pif-field${wide ? ' pif-field--wide' : ''}" data-pif-field="${key}" ${hidden ? 'hidden' : ''}>
      <span class="pif-label">${esc(LABELS[key])}${required ? ' <b class="pif-req">*</b>' : ''}</span>
      ${control}
      ${HINTS[key] && key !== 'duration_years' ? `<small class="pif-hint">${esc(HINTS[key])}</small>` : ''}
      <small class="pif-err" data-pif-err="${key}" role="alert"></small>
    </label>`;
  const select = (name, items, value, placeholder) => `<select class="to-select-course" name="${name}">
      ${placeholder ? `<option value="">${esc(placeholder)}</option>` : ''}
      ${items.map((o) => `<option value="${esc(o.value)}" ${String(o.value) === String(value ?? '') ? 'selected' : ''}>${esc(o.label)}</option>`).join('')}
    </select>`;
  const input = (name, value, attrs = '') => `<input class="to-select-course" name="${name}" value="${esc(value ?? '')}" autocomplete="off" ${attrs}>`;

  /** values: {name, unit_id, major_id, ...} (thiếu thì dùng mặc định). */
  async function mount(container, values = {}) {
    container.innerHTML = '<p class="pif-loading">Đang tải danh mục đơn vị, ngành…</p>';
    let options;
    try {
      options = await loadOptions();
    } catch (err) {
      // Không để form treo ở "Đang tải…": báo lỗi ngay trong form và cho thử lại.
      container.innerHTML = `<div class="pif-failed" role="alert"><span>${esc(err.message)}</span>
        <button type="button" class="to-btn to-btn--ghost" data-pif-retry>Thử lại</button></div>`;
      container.querySelector('[data-pif-retry]').addEventListener('click', () => mount(container, values).catch(() => {}));
      throw err;
    }
    const v = { ...DEFAULTS, last_updated: thisMonth(), ...Object.fromEntries(Object.entries(values).filter(([, x]) => x != null && x !== '')) };
    const majors = options.majors.map((m) => ({ value: m.id, label: m.name }));
    majors.push({ value: NEW_MAJOR, label: '+ Thêm ngành mới…' });
    container.innerHTML = `<div class="pif-tabs" role="tablist">
        <button type="button" class="pif-tab is-active" role="tab" data-pif-tab="info">Thông tin chung</button>
        <button type="button" class="pif-tab" role="tab" data-pif-tab="specs" title="Chọn ngành đào tạo trước">Chuyên ngành <span class="pif-tab__count" data-pif-spec-count></span></button>
      </div>
      <div class="pif-panel" data-pif-panel="info"><div class="pif-grid">
      ${field('unit_id', select('unit_id', options.units.map((u) => ({ value: u.id, label: u.name })), v.unit_id, 'Chọn khoa / trường'),
        { wide: true, required: true })}
      ${field('major_id', select('major_id', majors, v.major_id, 'Chọn ngành'), { required: true })}
      ${field('major_code', input('major_code', v.major_code, 'inputmode="numeric" maxlength="8" placeholder="VD: 7480201"'), { required: true })}
      ${field('new_major_name', input('new_major_name', '', 'maxlength="200" placeholder="VD: Kỹ thuật phần mềm"'), { required: true, hidden: true })}
      ${field('new_major_id', input('new_major_id', '', 'maxlength="20" placeholder="VD: KTPM"'), { required: true, hidden: true })}
      ${field('name', input('name', v.name, 'maxlength="200" placeholder="VD: Công nghệ thông tin đặc biệt"'), { required: true })}
      ${field('name_en', input('name_en', v.name_en, 'maxlength="200" placeholder="VD: Special Information Technology Programme"'))}
      ${field('level', select('level', options.levels, v.level), { required: true })}
      ${field('study_mode', select('study_mode', options.study_modes, v.study_mode), { required: true })}
      ${field('duration_years', `<div class="pif-unit">${input('duration_years', v.duration_years, 'type="number" min="1" max="6" step="0.5"')}<span>năm</span></div>`, { required: true })}
      ${field('language', select('language', options.languages, v.language), { required: true })}
      ${field('degree_name', input('degree_name', v.degree_name, 'maxlength="200" placeholder="VD: Cử nhân Công nghệ thông tin"'), { required: true })}
      ${field('degree_name_en', input('degree_name_en', v.degree_name_en, 'maxlength="200" placeholder="VD: Bachelor of Information Technology"'))}
      ${field('last_updated', input('last_updated', v.last_updated, 'type="month"'), { required: true })}
      </div></div>
      <div class="pif-panel" data-pif-panel="specs" hidden>
        ${field('specializations', '<div class="pif-specs" data-pif-specs></div>', { wide: true })}
      </div>`;

    const el = (name) => container.querySelector(`[name="${name}"]`);
    // Chuyên ngành: đã chọn (id) + tạo mới chưa lưu ({id, name}).
    container._pif = { options, chosen: new Set((values.specializations || []).map((x) => x.id || x)), created: [] };
    renderSpecs(container);
    if (!container.dataset.pifBound) {
      container.dataset.pifBound = '1';
      container.addEventListener('change', (e) => {
        if (e.target.name === 'major_id') {
          // Gợi ý mã ngành đã dùng cho ngành này nếu ô còn trống hoặc đang là gợi ý của ngành trước.
          const suggested = currentMajor(container)?.code || '';
          if (['', container._pif.suggestedCode].includes(el('major_code').value.trim())) {
            el('major_code').value = suggested; container._pif.suggestedCode = suggested;
          }
          const adding = e.target.value === NEW_MAJOR;
          ['new_major_name', 'new_major_id'].forEach((k) => { container.querySelector(`[data-pif-field="${k}"]`).hidden = !adding; });
          if (adding) el('new_major_name').focus();
          // Chuyên ngành thuộc ngành: đổi ngành thì chọn lại.
          container._pif.chosen.clear(); container._pif.created = [];
          renderSpecs(container);
        }
        if (e.target.matches('[data-pif-spec]')) {
          const { chosen } = container._pif;
          if (e.target.checked) chosen.add(e.target.value); else chosen.delete(e.target.value);
          const n = chosen.size + container._pif.created.length;
          container.querySelector('[data-pif-spec-count]').textContent = n ? `(${n})` : '';
          container.dispatchEvent(new Event('input', { bubbles: true }));
        }
      });
      container.addEventListener('click', (e) => {
        const tab = e.target.closest('[data-pif-tab]');
        if (tab && !tab.disabled) { e.preventDefault(); showTab(container, tab.dataset.pifTab); return; }
        if (e.target.closest('[data-pif-spec-add]')) { e.preventDefault(); addSpec(container); }
        const drop = e.target.closest('[data-pif-spec-drop]');
        if (drop) {
          container._pif.created = container._pif.created.filter((x) => x.id !== drop.dataset.pifSpecDrop);
          renderSpecs(container); container.dispatchEvent(new Event('input', { bubbles: true }));
        }
      });
      container.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' && e.target.matches('[data-pif-new-spec-name], [data-pif-new-spec-id]')) { e.preventDefault(); addSpec(container); }
      });
      // Bộ gõ tiếng Việt xong một chữ thì chạy lại bộ lọc bên dưới.
      container.addEventListener('compositionend', (e) => e.target.dispatchEvent(new Event('input', { bubbles: true })));
      container.addEventListener('input', (e) => {
        // Mã số ngành: chỉ số; các trường tên: chỉ chữ cái (có dấu) và khoảng trắng.
        if (e.isComposing) return;   // đang gõ dấu tiếng Việt: chờ bộ gõ xong, tránh làm hỏng chữ đang gõ
        // Chỉ ghi lại value khi thật sự có ký tự bị loại: ghi đè mỗi lần gõ làm bộ gõ (Unikey/EVKey) mất chữ.
        const strip = (re) => { const v = e.target.value.replace(re, ''); if (v !== e.target.value) e.target.value = v; };
        if (e.target.name === 'major_code') strip(/\D/g);
        else if (['name', 'name_en'].includes(e.target.name)) strip(/[^\p{L}\p{M}\s()\-_]/gu);
        else if (['degree_name', 'degree_name_en', 'new_major_name'].includes(e.target.name)
          || e.target.matches('[data-pif-new-spec-name]')) strip(/[^\p{L}\p{M}\s]/gu);
        if (e.target.name === 'new_major_name' && !el('new_major_id').dataset.touched) {
          el('new_major_id').value = initials(e.target.value); setError(container, 'new_major_id', '');
        }
        if (e.target.name === 'new_major_id') e.target.dataset.touched = e.target.value ? '1' : '';
        if (e.target.matches('[data-pif-new-spec-name]')) {
          const idInput = container.querySelector('[data-pif-new-spec-id]');
          if (!idInput.dataset.touched) idInput.value = initials(e.target.value);
        }
        if (e.target.matches('[data-pif-new-spec-id]')) e.target.dataset.touched = e.target.value ? '1' : '';
      });
      container.addEventListener('input', (e) => {
        const key = e.target.closest('[data-pif-field]')?.dataset.pifField;
        if (key) setError(container, key, '');
      });
    }
  }

  /** Ngành đang chọn; ngành mới chưa lưu thì chưa có chuyên ngành nào. */
  function currentMajor(container) {
    const id = container.querySelector('[name="major_id"]')?.value;
    if (id === NEW_MAJOR) return { id, specializations: [] };
    return container._pif.options.majors.find((m) => m.id === id);
  }

  function renderSpecs(container) {
    const holder = container.querySelector('[data-pif-specs]');
    if (!holder) return;
    const { chosen, created } = container._pif;
    const majorId = container.querySelector('[name="major_id"]')?.value;
    // Chưa chọn ngành: khóa tab chuyên ngành.
    const tab = container.querySelector('[data-pif-tab="specs"]');
    tab.disabled = !majorId;
    tab.title = majorId ? '' : 'Chọn ngành đào tạo trước';
    container.querySelector('[data-pif-spec-count]').textContent = chosen.size + created.length ? `(${chosen.size + created.length})` : '';
    if (!majorId) { holder.innerHTML = ''; showTab(container, 'info'); return; }
    const major = currentMajor(container) || { specializations: [] };
    const existing = (major.specializations || []).map((x) => `<label class="pif-spec">
        <input type="checkbox" data-pif-spec value="${esc(x.id)}" ${chosen.has(x.id) ? 'checked' : ''}>
        <span>${esc(x.name)}</span><small>${esc(x.id)}</small></label>`).join('');
    const pending = created.map((x) => `<span class="pif-spec pif-spec--new"><span>${esc(x.name)}</span><small>${esc(x.id)} · mới</small>
        <button type="button" data-pif-spec-drop="${esc(x.id)}" title="Bỏ">✕</button></span>`).join('');
    holder.innerHTML = `<div class="pif-specs__list">${existing || pending ? existing + pending
        : '<p class="pif-specs__empty">Ngành này chưa có chuyên ngành. CTĐT không có chuyên ngành thì để trống.</p>'}</div>
      <div class="pif-specs__new">
        <input class="to-select-course" data-pif-new-spec-name maxlength="200" placeholder="Thêm chuyên ngành mới, VD: An toàn thông tin">
        <input class="to-select-course" data-pif-new-spec-id maxlength="20" placeholder="Mã, VD: ATTT">
        <button type="button" class="to-btn to-btn--ghost" data-pif-spec-add>+ Thêm</button>
      </div>`;
  }

  function showTab(container, name) {
    container.querySelectorAll('[data-pif-tab]').forEach((t) => {
      t.classList.toggle('is-active', t.dataset.pifTab === name); t.setAttribute('aria-selected', String(t.dataset.pifTab === name));
    });
    container.querySelectorAll('[data-pif-panel]').forEach((p) => { p.hidden = p.dataset.pifPanel !== name; });
  }

  function addSpec(container) {
    const nameInput = container.querySelector('[data-pif-new-spec-name]');
    const idInput = container.querySelector('[data-pif-new-spec-id]');
    const name = nameInput.value.trim().replace(/\s+/g, ' ');
    const id = (idInput.value.trim() || initials(name)).toUpperCase();
    const { created } = container._pif;
    const major = currentMajor(container);
    if (!major) return setError(container, 'specializations', 'Chọn ngành đào tạo trước.');
    if (!name) return setError(container, 'specializations', 'Nhập tên chuyên ngành mới.');
    if (!SHORT_ID.test(id)) return setError(container, 'specializations', 'Mã chuyên ngành gồm 2–20 chữ in hoa/số, bắt đầu bằng chữ (VD: ATTT).');
    const clash = [...(major.specializations || []), ...created];
    if (clash.some((x) => x.name.toLowerCase() === name.toLowerCase())) return setError(container, 'specializations', `Ngành đã có chuyên ngành "${name}".`);
    if (clash.some((x) => x.id === id)) return setError(container, 'specializations', `Mã ${id} đã được dùng.`);
    created.push({ id, name });
    setError(container, 'specializations', '');
    renderSpecs(container);
    container.dispatchEvent(new Event('input', { bubbles: true }));
  }

  function collect(container) {
    const value = (name) => container.querySelector(`[name="${name}"]`)?.value.trim() ?? '';
    const name = value('name');
    const newMajor = value('major_id') === NEW_MAJOR
      ? { id: value('new_major_id').toUpperCase(), name: value('new_major_name').replace(/\s+/g, ' ') } : null;
    return {
      name,
      info: {
        unit_id: value('unit_id'), major_id: newMajor ? newMajor.id : value('major_id'), major_code: value('major_code'),
        ...(newMajor ? { new_major: newMajor } : {}),
        name_en: value('name_en'), level: value('level'), study_mode: value('study_mode'),
        duration_years: value('duration_years'), language: value('language'), degree_name: value('degree_name'),
        degree_name_en: value('degree_name_en'), last_updated: value('last_updated'),
        specializations: container._pif ? [...container._pif.chosen] : [],
        new_specializations: container._pif ? container._pif.created.map((x) => ({ ...x })) : [],
      },
    };
  }

  function setError(container, key, text) {
    const holder = container.querySelector(`[data-pif-field="${key}"]`);
    if (!holder) return;
    if (text) showTab(container, holder.closest('[data-pif-panel]')?.dataset.pifPanel || 'info');
    holder.classList.toggle('has-error', Boolean(text));
    holder.querySelector('[data-pif-err]').textContent = text || '';
  }

  /** Kiểm tra phía trình duyệt; trả về thông báo lỗi đầu tiên (hoặc ''). Máy chủ vẫn kiểm tra lại. */
  function validate(container) {
    Object.keys(LABELS).forEach((k) => setError(container, k, ''));
    const { name, info } = collect(container);
    const errors = {};
    if (info.new_major) {
      const { id, name: majorName } = info.new_major;
      const majors = container._pif.options.majors;
      if (!majorName) errors.new_major_name = 'Vui lòng nhập tên ngành mới.';
      else if (majors.some((m) => m.name.trim().toLowerCase() === majorName.toLowerCase())) errors.new_major_name = `Ngành "${majorName}" đã có, hãy chọn trong danh sách.`;
      if (!SHORT_ID.test(id)) errors.new_major_id = 'Mã ngành không hợp lệ.';
      else if (majors.some((m) => m.id === id)) errors.new_major_id = `Mã ${id} đã được dùng.`;
    }
    ['unit_id', ...(info.new_major ? [] : ['major_id']), 'major_code', 'level', 'study_mode', 'duration_years', 'language', 'degree_name', 'last_updated']
      .forEach((k) => { if (!info[k]) errors[k] = 'Vui lòng nhập ' + LABELS[k].toLowerCase() + '.'; });
    if (!name) errors.name = 'Vui lòng nhập tên chương trình.';
    if (info.major_code && !/^\d{6,8}$/.test(info.major_code)) errors.major_code = HINTS.major_code;
    const years = Number(info.duration_years);
    if (info.duration_years && !(years >= 1 && years <= 6 && Number.isInteger(years * 2))) errors.duration_years = HINTS.duration_years;
    Object.entries(errors).forEach(([k, text]) => setError(container, k, text));
    const first = Object.keys(errors)[0];
    if (first) container.querySelector(`[data-pif-field="${first}"] input, [data-pif-field="${first}"] select`)?.focus();
    return first ? errors[first] : '';
  }

  /** Lỗi máy chủ -> thông báo tiếng Việt (và đánh dấu ô nếu có container). */
  function explain(code, container) {
    const [kind, detail] = String(code || '').split(':');
    let text = null;
    if (kind === 'PROGRAM_INFO_REQUIRED') text = `Vui lòng nhập ${(LABELS[detail] || detail).toLowerCase()}.`;
    if (kind === 'INVALID_PROGRAM_INFO') text = `${LABELS[detail] || detail} không hợp lệ.${HINTS[detail] ? ' ' + HINTS[detail] : ''}`;
    const SPEC = {
      SPECIALIZATION_IN_USE: `Không bỏ được chuyên ngành ${detail}: khung CTĐT còn học phần của chuyên ngành này. Hãy chuyển hoặc bỏ các học phần đó trước.`,
      SPECIALIZATION_NOT_IN_MAJOR: `Chuyên ngành ${detail} không thuộc ngành đã chọn.`,
      SPECIALIZATION_NOT_FOUND: `Không tìm thấy chuyên ngành ${detail}.`,
      SPECIALIZATION_ID_TAKEN: `Mã chuyên ngành ${detail} đã được dùng trong ontology, hãy chọn mã khác.`,
      SPECIALIZATION_NAME_TAKEN: `Ngành đã có chuyên ngành "${detail}".`,
      INVALID_SPECIALIZATION_ID: `Mã chuyên ngành ${detail} không hợp lệ (2–20 chữ in hoa/số, bắt đầu bằng chữ).`,
      SPECIALIZATION_NAME_REQUIRED: 'Nhập tên chuyên ngành mới.',
    };
    if (SPEC[kind]) { text = SPEC[kind]; if (container) setError(container, 'specializations', text); return text; }
    const MAJOR = {
      MAJOR_NAME_REQUIRED: ['new_major_name', 'Vui lòng nhập tên ngành mới.'],
      MAJOR_NAME_TAKEN: ['new_major_name', `Ngành "${detail}" đã có, hãy chọn trong danh sách.`],
      MAJOR_ID_TAKEN: ['new_major_id', `Mã ${detail} đã được dùng trong ontology, hãy chọn mã khác.`],
      INVALID_MAJOR_ID: ['new_major_id', `Mã ngành không hợp lệ. ${HINTS.new_major_id}`],
    };
    if (MAJOR[kind]) { if (container) setError(container, ...MAJOR[kind]); return MAJOR[kind][1]; }
    if (kind === 'DURATION_TOO_SHORT') {
      text = `Thời gian đào tạo quá ngắn: khung đang có học phần ở học kỳ ${detail}. Hãy dời học phần sang học kỳ sớm hơn trước.`;
      if (container) setError(container, 'duration_years', text);
      return text;
    }
    if (text && container) setError(container, detail, text);
    return text;
  }

  /** Chuyên ngành đang chọn trong form (kể cả chuyên ngành mới chưa lưu): [{id, name}]. */
  function selectedSpecializations(container) {
    const state = container._pif; if (!state) return [];
    const major = currentMajor(container);
    const known = (major?.specializations || []).filter((x) => state.chosen.has(x.id));
    return [...known, ...state.created];
  }

  /** Sau khi lưu: ngành/chuyên ngành mới đã vào ontology nên lần mở form sau phải tải lại danh mục. */
  const forgetOptions = () => { optionsPromise = null; };

  window.ProgramInfoForm = { mount, collect, validate, explain, loadOptions, forgetOptions, selectedSpecializations };
})();
