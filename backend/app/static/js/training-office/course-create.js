(() => {
  'use strict';
  const trigger = document.querySelector('[data-dialog-open="course"]');
  if (!trigger) return;

  const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const REQ = '<span class="toh-req" aria-hidden="true">*</span>';
  const readJson = (selector) => { try { return JSON.parse(document.querySelector(selector)?.textContent || 'null'); } catch { return null; } };
  const options = readJson('[data-course-form-options]') || {};
  const catalog = (readJson('[data-course-catalog]') || []).filter((c) => !c.archived);
  const levels = options.levels || ['Đại học', 'Sau đại học'];  // danh mục do máy chủ cung cấp (LEVELS)
  const units = options.units || { top: [], children: {} };

  const ERRORS = {
    COURSE_ALREADY_EXISTS: ['course_code', 'Mã học phần đã tồn tại.'],
    INVALID_COURSE_CODE: ['course_code', 'Mã học phần chỉ gồm chữ và số (2–64 ký tự).'],
    INVALID_COURSE_NAME: ['name', 'Tên phải có chữ, chỉ gồm chữ, số và ( ) [ ] / - _ + . , &'],
    INVALID_COURSE_NAME_EN: ['name_en', 'Tên phải có chữ, chỉ gồm chữ, số và ( ) [ ] / - _ + . , &'],
    INVALID_CREDITS: ['credits', 'Số tín chỉ không hợp lệ.'],
    INVALID_COURSE_DATA: ['name', 'Thông tin học phần không hợp lệ (kiểm tra tên và số tín chỉ 0–30).'],
    LEVEL_REQUIRED: ['level', 'Vui lòng chọn trình độ đào tạo.'],
    INVALID_LEVEL: ['level', 'Trình độ đào tạo không hợp lệ.'],
    UNIT_REQUIRED: ['unit_top', 'Vui lòng chọn đơn vị quản lý.'],
    UNIT_NOT_FOUND: ['unit_top', 'Đơn vị quản lý không tồn tại.'],
    UNIT_SUBUNIT_REQUIRED: ['unit_child', 'Vui lòng chọn khoa/bộ môn trực thuộc.'],
    RELATION_CONFLICT: ['prerequisites', 'Một học phần không thể vừa là tiên quyết vừa là song hành.'],
  };

  // Ô tên học phần (form thêm và form sửa): chỉ giữ chữ, số và ( ) [ ] / - _ + . , & — máy chủ kiểm tra lại.
  const NAME_RULE = 'Tên học phần chỉ gồm chữ, số và các ký tự ( ) [ ] / - _ + . , &';
  let lastNotice = 0;
  function cleanName(event) {
    const input = event.target;
    // Đang gõ dấu tiếng Việt thì chờ bộ gõ hoàn tất mới lọc.
    if (event.isComposing || !input.matches?.('[data-course-name]')) return;
    const clean = (text) => text.replace(/[^\p{L}\p{M}\p{Nd} ()[\]/\-_+.,&]/gu, '');
    const value = clean(input.value);
    if (value === input.value) return;
    const caret = clean(input.value.slice(0, input.selectionStart)).length;
    input.value = value;
    input.setSelectionRange(caret, caret);
    if (Date.now() - lastNotice > 3000) {
      lastNotice = Date.now();
      window.UIComponents.showAlert(NAME_RULE + '.', { type: 'warning' });
    }
  }
  // Chỉ làm sạch khi rời ô: bộ gõ (Unikey/EVKey) sửa chữ vừa gõ bằng cách xóa rồi chèn lại, ghi đè value giữa chừng làm mất chữ.
  document.addEventListener('focusout', cleanName, true);
  document.addEventListener('change', cleanName, true);

  async function request(body) {
    const response = await fetch('/api/training-office/courses', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    const payload = await response.json();
    if (!response.ok || !payload.success) throw Object.assign(new Error(payload.error || 'Không thể xử lý yêu cầu.'), { code: payload.error || '' });
    return payload.data;
  }

  // Chọn nhiều học phần: ô chọn + danh sách thẻ đã chọn.
  function multiPicker(name, label, placeholder, taken) {
    const wrap = document.createElement('div');
    wrap.className = 'toh-field';
    wrap.innerHTML = `<span>${esc(label)}</span><div class="toh-chips" data-chips></div>
      <select name="${name}"></select>`;
    const select = wrap.querySelector('select'), chips = wrap.querySelector('[data-chips]');
    const picked = [];
    const refresh = () => {
      select.innerHTML = `<option value="">${esc(placeholder)}</option>` + catalog
        .filter((c) => !picked.includes(c.code) && !taken().includes(c.code))
        .map((c) => `<option value="${esc(c.code)}">${esc(c.code)} - ${esc(c.name)}</option>`).join('');
      chips.innerHTML = picked.map((code) => {
        const c = catalog.find((x) => x.code === code);
        return `<span class="toh-chipx"><strong>${esc(code)}</strong> ${esc(c?.name || '')}<button type="button" data-remove="${esc(code)}" aria-label="Bỏ ${esc(code)}">&times;</button></span>`;
      }).join('');
    };
    select.addEventListener('change', () => { if (select.value) { picked.push(select.value); refresh(); wrap.dispatchEvent(new CustomEvent('picked', { bubbles: true })); } });
    chips.addEventListener('click', (event) => {
      const button = event.target.closest('[data-remove]');
      if (button) { picked.splice(picked.indexOf(button.dataset.remove), 1); refresh(); wrap.dispatchEvent(new CustomEvent('picked', { bubbles: true })); }
    });
    return { wrap, picked, refresh };
  }

  function openCreate() {
    const body = document.createElement('div');
    body.className = 'toh-formgrid';
    body.innerHTML = `
      <div class="toh-row2">
        <label class="toh-field"><span>Mã học phần ${REQ}</span><input name="course_code" class="toh-codeinput" maxlength="64" autocomplete="off" autocapitalize="characters" spellcheck="false"></label>
        <label class="toh-field"><span>Số tín chỉ ${REQ}</span><input name="credits" type="number" min="0" max="10" step="1" inputmode="numeric" data-int-only></label>
      </div>
      <label class="toh-field"><span>Tên học phần (tiếng Việt) ${REQ}</span><input name="name" data-course-name maxlength="200" autocomplete="off"></label>
      <label class="toh-field"><span>Tên học phần (tiếng Anh) ${REQ}</span><input name="name_en" data-course-name maxlength="200" autocomplete="off"></label>
      <label class="toh-field"><span>Đào tạo trình độ ${REQ}</span><select name="level">
        <option value="">Chọn trình độ</option>${levels.map((l) => `<option value="${esc(l)}">${esc(l)}</option>`).join('')}</select></label>
      <div class="toh-field"><span>Đơn vị quản lý học phần ${REQ}</span>
        <select name="unit_top"><option value="">Chọn khoa / trường / trung tâm</option>${units.top.map((u) => `<option value="${esc(u.id)}">${esc(u.name)}</option>`).join('')}</select>
      </div>
      <label class="toh-field" data-child-wrap hidden><span>Khoa / bộ môn trực thuộc ${REQ}</span><select name="unit_child"></select></label>
      <p class="toh-formerr" data-err role="alert"></p>`;
    const field = (name) => body.querySelector(`[name="${name}"]`);

    const prereq = multiPicker('prerequisites', 'Học phần tiên quyết', 'Chọn học phần tiên quyết...', () => coreq.picked);
    const coreq = multiPicker('corequisites', 'Học phần song hành', 'Chọn học phần song hành...', () => prereq.picked);
    body.insertBefore(prereq.wrap, body.querySelector('[data-err]'));
    body.insertBefore(coreq.wrap, body.querySelector('[data-err]'));
    // Mục "Điểm trung bình tích lũy" đặt dưới cùng, ngay trước vùng báo lỗi.
    body.querySelector('[data-err]').insertAdjacentHTML('beforebegin', `
      <fieldset class="tcf-radio">
        <legend>Điểm trung bình tích lũy</legend>
        <label><input type="radio" name="excluded_from_accumulation" value="false" checked> Có tính</label>
        <label><input type="radio" name="excluded_from_accumulation" value="true"> Không tính</label>
        <small>Nếu chọn "Không tính": học phần vẫn giữ số tín chỉ, nhưng không cộng vào tín chỉ tích lũy, điểm trung bình học kỳ và điểm trung bình tích lũy.</small>
      </fieldset>
    `);
    prereq.refresh(); coreq.refresh();
    body.addEventListener('picked', () => { prereq.refresh(); coreq.refresh(); });

    // Select 2 chỉ hiện khi đơn vị ở select 1 có đơn vị trực thuộc (3 trường và Khoa KHXH&NV).
    field('unit_top').addEventListener('change', () => {
      const kids = units.children[field('unit_top').value] || [];
      const wrap = body.querySelector('[data-child-wrap]');
      wrap.hidden = !kids.length;
      field('unit_child').innerHTML = `<option value="">Chọn khoa / bộ môn</option>` + kids.map((u) => `<option value="${esc(u.id)}">${esc(u.name)}</option>`).join('');
    });
    // Không sửa nội dung ô khi bộ gõ tiếng Việt đang ghép chữ (sẽ làm mất chữ vừa gõ); ghép xong mới bỏ dấu và viết hoa.
    const codeInput = field('course_code');
    const cleanCode = () => {
      const clean = (text) => text.normalize('NFD').replace(/đ/gi, 'D').replace(/[^A-Za-z0-9]/g, '').toUpperCase();
      const value = clean(codeInput.value);
      if (value === codeInput.value) return;
      const caret = clean(codeInput.value.slice(0, codeInput.selectionStart)).length;
      codeInput.value = value;
      codeInput.setSelectionRange(caret, caret);
    };
    codeInput.addEventListener('input', (event) => { if (!event.isComposing) cleanCode(); });
    codeInput.addEventListener('compositionend', cleanCode);

    window.UIDialogs.autoClearErrors(body);
    window.UIDialogs.open({ title: 'Thêm học phần mới', body, actions: [
      { label: 'Hủy', variant: 'outline' },
      { label: 'Thêm học phần', onClick: async () => {
        window.UIDialogs.clearFieldErrors(body);
        const errors = {};
        const name = field('name').value.trim().replace(/\s+/g, ' ');
        cleanCode();
        const code = field('course_code').value.trim();
        const credits = field('credits').value;
        if (!name) errors.name = 'Vui lòng nhập tên tiếng Việt.';
        if (!code) errors.course_code = 'Vui lòng nhập mã học phần.';
        else if (code.length < 2) errors.course_code = 'Mã học phần phải có ít nhất 2 ký tự.';
        if (credits === '') errors.credits = 'Vui lòng nhập số tín chỉ.';
        else if (Number(credits) < 0 || Number(credits) > 10 || !Number.isInteger(Number(credits))) errors.credits = 'Số tín chỉ phải là số nguyên từ 0 đến 10.';
        if (!field('level').value) errors.level = 'Vui lòng chọn trình độ đào tạo.';
        if (!field('unit_top').value) errors.unit_top = 'Vui lòng chọn đơn vị quản lý.';
        else if ((units.children[field('unit_top').value] || []).length && !field('unit_child').value) errors.unit_child = 'Vui lòng chọn khoa / bộ môn trực thuộc.';
        if (Object.keys(errors).length) {
          Object.entries(errors).forEach(([key, message]) => window.UIDialogs.setFieldError(body, key, message));
          field(Object.keys(errors)[0]).focus();
          return false;
        }
        try {
          const created = await request({
            course_code: code, name, name_en: field('name_en').value.trim(), credits: Number(credits), level: field('level').value,
            unit_id: field('unit_child').value || field('unit_top').value, prerequisites: prereq.picked, corequisites: coreq.picked,
            excluded_from_accumulation: body.querySelector('[name="excluded_from_accumulation"]:checked').value === 'true' });
          setTimeout(async () => { await window.UIDialogs.alert(`Đã thêm học phần ${created.code} - ${created.name} vào ontology.`, 'Thêm học phần thành công'); location.reload(); }, 0);
        } catch (err) {
          const [target, message] = ERRORS[err.code] || (String(err.code).startsWith('COURSE_NOT_FOUND') ? ['prerequisites', 'Học phần được chọn không tồn tại.'] : []);
          if (target) window.UIDialogs.setFieldError(body, target, message); else body.querySelector('[data-err]').textContent = err.message;
          return false;
        }
      } },
    ] });
    field('course_code').focus();
  }

  // Chặn modal cũ của dashboard.js (chạy ở pha capture, trước khi tới nút).
  document.addEventListener('click', (event) => {
    if (!event.target.closest('[data-dialog-open="course"]')) return;
    event.preventDefault(); event.stopImmediatePropagation(); openCreate();
  }, true);
})();
