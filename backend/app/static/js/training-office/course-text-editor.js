(() => {
  'use strict';
  // Ô nhập "Mô tả học phần" và danh sách "Chuẩn đầu ra (CLO)", dùng chung cho form thêm và form sửa học phần.
  // Nhãn a, b, c… chỉ để hiển thị theo vị trí; máy chủ tự gán lại nhãn khi lưu.
  const MAX_OUTCOMES = 20, MAX_TEXT = 1000, MAX_DESCRIPTION = 5000;
  const DEFAULT_LEVELS = ['Biết', 'Nhớ', 'Hiểu', 'Vận dụng', 'Phân tích', 'Đánh giá', 'Sáng tạo'];
  const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const letter = (index) => String.fromCharCode(97 + index);

  const CHEVRON = '<svg class="tcf-lvl__chev" viewBox="0 0 20 20" width="16" height="16" aria-hidden="true"><path d="M5 7.5l5 5 5-5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  const CHECK = '<svg class="tcf-lvl__check" viewBox="0 0 20 20" width="14" height="14" aria-hidden="true"><path d="M4 10.5l4 4 8-9" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  // Mỗi mức Bloom một tông màu (theo vị trí trong danh mục máy chủ) để nhìn là biết mức độ.
  const tone = (levels, level) => (level ? 1 + (levels.indexOf(level) % 7) : 0);

  function levelHtml(level, levels) {
    return `<div class="tcf-lvl" data-lvl data-tone="${tone(levels, level)}">
      <input type="hidden" data-clo-level value="${esc(level)}">
      <button type="button" class="tcf-lvl__btn" data-lvl-btn aria-haspopup="listbox" aria-expanded="false" aria-label="Mức độ CLO">
        <i class="tcf-lvl__dot"></i><span class="tcf-lvl__text" data-lvl-text>${esc(level || 'Mức độ')}</span>${CHEVRON}
      </button>
      <ul class="tcf-lvl__list" role="listbox" data-lvl-list hidden>
        <li role="option" data-value="" class="tcf-lvl__opt tcf-lvl__opt--none" aria-selected="${level ? 'false' : 'true'}">Chưa chọn${CHECK}</li>
        ${levels.map((l) => `<li role="option" data-value="${esc(l)}" data-tone="${tone(levels, l)}" class="tcf-lvl__opt" aria-selected="${l === level}"><i class="tcf-lvl__dot"></i>${esc(l)}${CHECK}</li>`).join('')}
      </ul></div>`;
  }

  function rowHtml(outcome, index, levels) {
    return `<li class="tcf-clo__row" data-clo-row>
      <span class="tcf-clo__label" data-clo-label>${letter(index)}.</span>
      <textarea data-clo-text rows="2" maxlength="${MAX_TEXT}" placeholder="Nội dung chuẩn đầu ra, ví dụ: Sử dụng được kiểu tập trong cài đặt chương trình" aria-label="Nội dung CLO">${esc(outcome.text)}</textarea>
      ${levelHtml(outcome.level || '', levels)}
      <button type="button" class="tcf-clo__remove" data-clo-remove aria-label="Xóa CLO" title="Xóa CLO">&times;</button>
    </li>`;
  }

  // ---- Dropdown chọn mức độ (thay <select> gốc, không tạo được giao diện đẹp) ----
  const closeAll = (except) => document.querySelectorAll('.tcf-lvl.is-open').forEach((box) => { if (box !== except) closeLevel(box); });
  function closeLevel(box) {
    box.classList.remove('is-open', 'drop-up');
    box.querySelector('[data-lvl-list]').hidden = true;
    box.querySelector('[data-lvl-btn]').setAttribute('aria-expanded', 'false');
  }
  function openLevel(box) {
    closeAll(box);
    const list = box.querySelector('[data-lvl-list]');
    list.hidden = false; box.classList.add('is-open');
    box.querySelector('[data-lvl-btn]').setAttribute('aria-expanded', 'true');
    // Không đủ chỗ phía dưới thì mở lên trên.
    const rect = box.getBoundingClientRect();
    box.classList.toggle('drop-up', window.innerHeight - rect.bottom < list.offsetHeight + 12 && rect.top > list.offsetHeight + 12);
    setActive(box, list.querySelector('[aria-selected="true"]'));
  }
  function setActive(box, option) {
    box.querySelectorAll('.tcf-lvl__opt.is-active').forEach((o) => o.classList.remove('is-active'));
    if (option) { option.classList.add('is-active'); option.scrollIntoView({ block: 'nearest' }); }
  }
  function chooseLevel(box, option, root) {
    const value = option.dataset.value;
    box.querySelector('[data-clo-level]').value = value;
    box.querySelector('[data-lvl-text]').textContent = value || 'Mức độ';
    box.dataset.tone = option.dataset.tone || '0';
    box.querySelectorAll('.tcf-lvl__opt').forEach((o) => o.setAttribute('aria-selected', String(o === option)));
    closeLevel(box);
    box.querySelector('[data-lvl-btn]').focus();
    showError(root, '');
  }
  document.addEventListener('click', (event) => closeAll(event.target.closest('.tcf-lvl')));

  // values: { description, outcomes:[{text, level}] }; levels: danh mục mức độ do máy chủ cung cấp.
  function html(values = {}, levels = DEFAULT_LEVELS) {
    const outcomes = values.outcomes || [];
    return `<div class="tcf-text" data-course-text data-levels="${esc(JSON.stringify(levels))}">
      <label class="toh-field tcf-text__desc"><span>Mô tả tóm tắt học phần</span>
        <textarea name="description" rows="4" maxlength="${MAX_DESCRIPTION}" placeholder="Tóm tắt nội dung và kiến thức học phần trang bị cho sinh viên">${esc(values.description || '')}</textarea>
      </label>
      <div class="tcf-clo" data-clo-editor>
        <div class="tcf-clo__head"><strong>Chuẩn đầu ra học phần (CLO)</strong>
          <button type="button" class="tcf-clo__add" data-clo-add>+ Thêm CLO</button></div>
        <ol class="tcf-clo__list" data-clo-list>${outcomes.map((o, i) => rowHtml(o, i, levels)).join('')}</ol>
        <p class="tcf-clo__empty" data-clo-empty ${outcomes.length ? 'hidden' : ''}>Chưa có chuẩn đầu ra nào.</p>
        <p class="tcf-err" data-clo-err role="alert" hidden></p>
      </div></div>`;
  }

  function bind(root) {
    const editor = root.querySelector('[data-course-text]');
    if (!editor || editor.dataset.bound) return;
    editor.dataset.bound = '1';
    const list = editor.querySelector('[data-clo-list]');
    const levels = JSON.parse(editor.dataset.levels || '[]');
    const sync = () => {
      const rows = [...list.querySelectorAll('[data-clo-row]')];
      rows.forEach((row, i) => { row.querySelector('[data-clo-label]').textContent = `${letter(i)}.`; });
      editor.querySelector('[data-clo-empty]').hidden = rows.length > 0;
      editor.querySelector('[data-clo-add]').disabled = rows.length >= MAX_OUTCOMES;
    };
    editor.addEventListener('click', (event) => {
      const box = event.target.closest('.tcf-lvl');
      if (box) {
        event.stopPropagation();
        const option = event.target.closest('.tcf-lvl__opt');
        if (option) chooseLevel(box, option, root);
        else if (event.target.closest('[data-lvl-btn]')) (box.classList.contains('is-open') ? closeLevel : openLevel)(box);
        return;
      }
      if (event.target.closest('[data-clo-add]')) {
        if (list.children.length >= MAX_OUTCOMES) return;
        list.insertAdjacentHTML('beforeend', rowHtml({ text: '', level: '' }, list.children.length, levels));
        sync(); list.lastElementChild.querySelector('textarea').focus();
      }
      const remove = event.target.closest('[data-clo-remove]');
      if (remove) { remove.closest('[data-clo-row]').remove(); sync(); showError(root, ''); }
    });
    editor.addEventListener('input', () => showError(root, ''));
    // Bàn phím: mũi tên chọn, Enter/Space xác nhận, Esc chỉ đóng danh sách (không đóng cả hộp thoại).
    editor.addEventListener('keydown', (event) => {
      const box = event.target.closest('.tcf-lvl');
      if (!box) return;
      const open = box.classList.contains('is-open');
      const options = [...box.querySelectorAll('.tcf-lvl__opt')];
      const index = options.findIndex((o) => o.classList.contains('is-active'));
      if (event.key === 'Escape' && open) { event.preventDefault(); event.stopPropagation(); closeLevel(box); box.querySelector('[data-lvl-btn]').focus(); }
      else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        event.preventDefault();
        if (!open) return openLevel(box);
        const next = (index + (event.key === 'ArrowDown' ? 1 : -1) + options.length) % options.length;
        setActive(box, options[next]);
      } else if ((event.key === 'Enter' || event.key === ' ') && open) {
        event.preventDefault(); const active = options[index]; if (active) chooseLevel(box, active, root);
      } else if (event.key === 'Tab' && open) closeLevel(box);
    });
    sync();
  }

  function showError(root, message) {
    const note = root.querySelector('[data-clo-err]');
    if (!note) return;
    note.textContent = message || ''; note.hidden = !message;
  }

  // Đọc giá trị trên form. Dòng CLO hoàn toàn trống bị bỏ qua; dòng có mức độ mà thiếu nội dung là lỗi.
  function read(root) {
    const editor = root.querySelector('[data-course-text]');
    if (!editor) return null;
    const description = editor.querySelector('[name="description"]').value.replace(/\s+/g, ' ').trim();
    const outcomes = [];
    let error = '';
    editor.querySelectorAll('[data-clo-row]').forEach((row, i) => {
      const text = row.querySelector('[data-clo-text]').value.replace(/\s+/g, ' ').trim();
      const level = row.querySelector('[data-clo-level]').value;
      if (!text && !level) return;
      if (!text && !error) error = `CLO ${letter(i)} chưa có nội dung.`;
      outcomes.push({ text, level });
    });
    showError(root, error);
    if (error) editor.querySelector('[data-clo-err]').scrollIntoView({ block: 'center', behavior: 'smooth' });
    return { description, outcomes, error };
  }

  const ERRORS = {
    INVALID_DESCRIPTION: `Mô tả tối đa ${MAX_DESCRIPTION} ký tự và không chứa ký tự điều khiển.`,
    INVALID_OUTCOMES: 'Danh sách chuẩn đầu ra không hợp lệ.',
    INVALID_OUTCOME_TEXT: `Mỗi CLO phải có nội dung (tối đa ${MAX_TEXT} ký tự).`,
    INVALID_OUTCOME_LEVEL: 'Mức độ CLO không hợp lệ.',
    TOO_MANY_OUTCOMES: `Mỗi học phần có tối đa ${MAX_OUTCOMES} CLO.`,
  };

  window.CourseTextEditor = { html, bind, read, showError, errors: ERRORS };
})();
