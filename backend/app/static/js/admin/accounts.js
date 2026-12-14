(() => {
  'use strict';
  const root = document.querySelector('[data-admin-accounts]');
  if (!root || root.dataset.section === 'home') return;

  const $ = (selector) => root.querySelector(selector);
  const esc = (value) => String(value ?? '').replace(/[&<>"']/g, (ch) => (
    { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]));
  const DEFAULT_PASSWORD = '123456789'; // mật khẩu mặc định của mọi tài khoản mới
  const MAJORS = ['Công Nghệ Thông Tin', 'Hệ thống thông tin quản lý', 'Khoa học máy tính'];
  const COHORT_OFFSET = 1958; // năm nhập học 2023 → khóa 65, 2024 → 66, ...
  const ROLE_LABEL = { student: 'Sinh viên', advisor: 'Cố vấn học tập', training_office: 'Phòng đào tạo' };
  const ERRORS = {
    INVALID_PASSWORD: 'Mật khẩu phải có từ 8 đến 256 ký tự.',
    STUDENT_IDS_REQUIRED: 'Không có sinh viên nào để tạo tài khoản.',
    TOO_MANY_STUDENTS: 'Mỗi lần chỉ tạo tối đa 500 tài khoản.',
    ACCOUNT_NOT_FOUND: 'Không tìm thấy tài khoản.',
    STUDENT_EXISTS: 'Sinh viên này đã có trong hệ thống.',
    INVALID_CLASS_CODE: 'Mã lớp không hợp lệ (2–32 ký tự chữ, số, dấu . _ - hoặc khoảng trắng).',
    INVALID_NAME: 'Họ tên chỉ được gồm chữ cái, chữ số và khoảng trắng, không có ký tự đặc biệt.',
    INVALID_MAJOR: 'Hãy chọn ngành học hợp lệ.',
    INVALID_YEAR: 'Năm nhập học không hợp lệ.',
    INVALID_USERNAME: 'Mã chỉ gồm chữ và số (3–64 ký tự), không có khoảng trắng hoặc ký tự đặc biệt.',
    NAME_REQUIRED: 'Vui lòng nhập họ và tên.',
    ACCOUNT_EXISTS: 'Mã đăng nhập này đã tồn tại.',
    CLASS_EXISTS: 'Mã lớp này đã tồn tại.',
    CLASS_NOT_FOUND: 'Lớp này chưa được tạo trong Quản lý lớp hành chính.',
    INVALID_COHORT: 'Khóa không hợp lệ.',
    COHORT_REQUIRED: 'Hãy chọn khóa.',
    CLASS_LOCKED: 'Lớp đang bị khóa, hãy mở khóa lớp trước.',
    CLASS_HAS_STUDENTS: 'Lớp còn sinh viên, hãy chuyển sinh viên sang lớp khác trước khi xóa.',
    UNIT_REQUIRED: 'Hãy chọn khoa/trường quản lý lớp.',
    UNIT_NOT_FOUND: 'Không tìm thấy khoa/trường đã chọn.',
    UNIT_NOT_ALLOWED: 'Lớp chỉ thuộc một khoa hoặc trường.',
  };

  async function api(path, options = {}) {
    const response = await fetch('/api/admin' + path, { headers: { 'Content-Type': 'application/json' }, ...options });
    const payload = await response.json();
    if (!response.ok || !payload.success) throw Object.assign(new Error(ERRORS[payload.error] || payload.error || 'Không thể xử lý yêu cầu.'), { code: payload.error });
    return payload.data;
  }
  const REQ = '<span class="toh-req" aria-hidden="true">*</span>';
  const NAME_RE = /^[\p{L}\p{M}\p{N}]+(?: [\p{L}\p{M}\p{N}]+)*$/u;
  // Chặn ký tự không hợp lệ ngay khi gõ/dán: mã chỉ chữ+số, tên chỉ chữ+khoảng trắng.
  // Không đụng vào ô khi bộ gõ tiếng Việt (Telex/VNI) đang ghép dấu: ghi đè value giữa chừng làm hỏng chữ.
  const restrict = (input, pattern) => {
    const clean = () => {
      const cleaned = input.value.normalize('NFC').replace(pattern, '');
      if (cleaned !== input.value) input.value = cleaned;
    };
    input.addEventListener('input', (event) => { if (!event.isComposing) clean(); });
    input.addEventListener('compositionend', clean);
  };
  const restrictCode = (input) => restrict(input, /[^A-Za-z0-9]/g);
  // Ô họ tên: tuyệt đối không ghi đè value khi đang gõ (bộ gõ tiếng Việt như Unikey/EVKey sửa chữ vừa gõ bằng cách xóa rồi chèn lại,
  // ghi đè giữa chừng làm hỏng dấu). Chỉ làm sạch khi rời ô; ký tự lạ vẫn bị chặn lúc bấm tạo tài khoản.
  const restrictName = (input) => input.addEventListener('change', () => {
    const cleaned = input.value.normalize('NFC').replace(/[^\p{L}\p{M}\p{N} ]/gu, '');
    if (cleaned !== input.value) input.value = cleaned;
  });
  // Lỗi hiển thị ngay dưới từng ô nhập.
  function setFieldError(body, name, message) {
    const label = body.querySelector(`[name="${name}"]`)?.closest('.toh-field');
    if (!label) return;
    let note = label.querySelector('.toh-field__err');
    if (!note) { note = document.createElement('p'); note.className = 'toh-field__err'; note.setAttribute('role', 'alert'); label.appendChild(note); }
    note.textContent = message || '';
    label.classList.toggle('has-error', Boolean(message));
  }
  function clearFieldErrors(body) {
    body.querySelectorAll('.toh-field').forEach((label) => {
      const input = label.querySelector('[name]');
      if (input) setFieldError(body, input.name, '');
    });
    const general = body.querySelector('[data-err]'); if (general) general.textContent = '';
  }
  // Gõ vào ô nào thì xóa lỗi của ô đó.
  function autoClearErrors(body) {
    const clear = (event) => { if (event.target.name) setFieldError(body, event.target.name, ''); };
    body.addEventListener('input', clear); body.addEventListener('change', clear);
  }
  // Gắn lỗi từ server vào đúng ô; lỗi không thuộc ô nào hiện ở dòng chung.
  function showServerError(body, err, map) {
    const target = map[err.code];
    if (target) setFieldError(body, target, err.message);
    else body.querySelector('[data-err]').textContent = err.message;
  }
  const icons = () => window.lucide?.createIcons && window.lucide.createIcons();
  const fail = (err) => window.UIDialogs.alert(err.message, 'Không thực hiện được');
  const fmtDate = (value) => (value ? String(value).slice(0, 10).split('-').reverse().join('/') : '—');

  const badge = (kind) => kind === 'none' ? '<span class="ui-badge ui-badge--warning ui-badge--dot">Chưa có</span>'
    : kind === 'disabled' ? '<span class="ui-badge ui-badge--danger ui-badge--dot">Đã khóa</span>'
    : '<span class="ui-badge ui-badge--success ui-badge--dot">Hoạt động</span>';
  const iconBtn = (act, id, icon, label, kind = '') =>
    `<button type="button" class="toh-iconbtn ${kind}" data-act="${act}" data-id="${esc(id)}" title="${label}" aria-label="${label} ${esc(id)}"><i data-lucide="${icon}"></i></button>`;
  const lockBtn = (disabled, id) => disabled
    ? iconBtn('enable', id, 'lock-open', 'Mở khóa tài khoản', 'toh-iconbtn--ok')
    : iconBtn('disable', id, 'lock', 'Khóa tài khoản', 'toh-iconbtn--danger');

  // ---- Modal xem thông tin (chỉ đọc, không có chức năng đổi mật khẩu)
  async function showInfo(username, reload) {
    let info;
    try { info = await api('/accounts/' + encodeURIComponent(username)); } catch (err) { return fail(err); }
    const rows = [['Mã đăng nhập', info.username], ['Họ tên', info.name], ['Vai trò', ROLE_LABEL[info.role] || info.role],
      ['Trạng thái', info.status === 'disabled' ? 'Đã khóa' : 'Hoạt động'], ['Ngày tạo', fmtDate(info.created_at)]];
    const p = info.profile || {};
    if (info.role === 'student') {
      rows.push(['Lớp', p.academic_class], ['Ngành học', p.major], ['Chuyên ngành', p.specialization], ['Năm nhập học', p.year_admitted],
        ['Khóa', p.cohort ? `K${p.cohort}` : '—'],
        ['Học kỳ hiện tại', p.current_semester], ['GPA tích lũy', p.gpa], ['Tín chỉ tích lũy', p.credits]);
    } else if (info.role === 'advisor') {
      rows.push(['Đơn vị', info.unit?.name || '—'], ['Lớp phụ trách', (p.classes || []).join(', ') || 'Chưa được phân công']);
    }
    const body = document.createElement('div');
    body.innerHTML = `<dl class="toh-info">${rows.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v ?? '—')}</dd>`).join('')}</dl>
      <p class="toh-info__note">Mật khẩu được lưu dạng mã hóa một chiều nên không thể xem hoặc đổi tại đây.</p>`;
    const disabled = info.status === 'disabled';
    window.UIDialogs.open({
      title: 'Thông tin tài khoản', body, actions: [
        { label: 'Đóng', variant: 'outline' },
        { label: disabled ? 'Mở khóa' : 'Khóa tài khoản', variant: disabled ? 'primary' : 'danger',
          onClick: async () => { await toggleLock(info.username, disabled ? 'enable' : 'disable', reload); } },
      ],
    });
  }

  async function toggleLock(username, act, reload) {
    const disable = act === 'disable';
    const ok = await window.UIDialogs.confirm({
      title: disable ? 'Khóa tài khoản?' : 'Mở khóa tài khoản?',
      message: disable ? `Tài khoản ${username} sẽ không thể đăng nhập cho đến khi được mở khóa.` : `Tài khoản ${username} sẽ đăng nhập lại được.`,
      confirmLabel: disable ? 'Khóa tài khoản' : 'Mở khóa', danger: disable,
    });
    if (!ok) return;
    try {
      await api(`/student-accounts/${encodeURIComponent(username)}/status`, { method: 'PUT', body: JSON.stringify({ status: disable ? 'disabled' : 'approved' }) });
      await reload();
    } catch (err) { fail(err); }
  }

  // =============== Sinh viên ===============
  function initStudents() {
    const state = { students: [], classList: [], classCohort: {} };
    const statusOf = (s) => (!s.has_account ? 'none' : s.status === 'disabled' ? 'disabled' : 'active');

    function visible() {
      const query = $('[data-ac-search]').value.trim().toLowerCase();
      const filter = $('[data-ac-filter]').value;
      return state.students.filter((s) => (!filter || statusOf(s) === filter) &&
        (!query || s.student_id.toLowerCase().includes(query) || String(s.name).toLowerCase().includes(query)));
    }
    function render() {
      const rows = visible();
      $('[data-ac-rows]').innerHTML = rows.map((s, i) => {
        const info = s.has_account ? iconBtn('info', s.student_id, 'eye', 'Xem thông tin', 'toh-iconbtn--primary') : '';
        const action = s.has_account ? lockBtn(s.status === 'disabled', s.student_id) : iconBtn('create', s.student_id, 'user-plus', 'Tạo tài khoản', 'toh-iconbtn--primary');
        return `<tr ${s.has_account ? `data-row-open="${esc(s.student_id)}"` : ''}><td class="col-stt">${i + 1}</td><td>${esc(s.student_id)}</td><td>${esc(s.name)}</td><td>${esc(s.academic_class)}</td>
          <td>${badge(statusOf(s))}</td><td class="ui-table__actions"><span class="toh-actions">${info}${action}</span></td></tr>`;
      }).join('') || '<tr><td colspan="6" class="ui-table__empty">Không có sinh viên phù hợp.</td></tr>';
      $('[data-ac-summary]').textContent = `Hiển thị ${rows.length} / ${state.students.length} · ${state.students.filter((s) => !s.has_account).length} chưa có tài khoản`;
      icons();
    }
    async function load() {
      state.students = (await api('/student-accounts')).students; render();
      // Lớp cho phép thêm sinh viên: mọi lớp đã tạo (kể cả lớp chưa có sinh viên), trừ lớp đang khóa.
      const info = await api('/classes').then((d) => d.classes.filter((c) => !c.locked)).catch(() => []);
      state.classList = info.map((c) => c.academic_class);
      state.classCohort = Object.fromEntries(info.map((c) => [c.academic_class, c.cohort]));
    }
    async function createExisting(id) {
      try {
        await api('/student-accounts', { method: 'POST', body: JSON.stringify({ student_ids: [id], password_mode: 'fixed', password: DEFAULT_PASSWORD }) });
        await load();
        window.UIDialogs.alert(`Đã tạo tài khoản ${id}. Mật khẩu mặc định: ${DEFAULT_PASSWORD}`, 'Tạo tài khoản thành công');
      } catch (err) { fail(err); }
    }

    function openAdd() {
      const classes = [...new Set([...state.classList, ...(state.classList.length ? [] : state.students.map((s) => s.academic_class))])].filter((c) => c && c !== 'Chưa xếp lớp').sort();
      const thisYear = new Date().getFullYear();
      const years = Array.from({ length: thisYear - 2019 }, (_, i) => thisYear - i);
      const body = document.createElement('div');
      body.className = 'toh-formgrid';
      body.innerHTML = `
        <label class="toh-field"><span>Mã sinh viên ${REQ}</span><input name="student_id" maxlength="64" placeholder="Ví dụ: SV365" autocomplete="off" required></label>
        <label class="toh-field"><span>Họ và tên ${REQ}</span><input name="name" maxlength="120" placeholder="Nguyễn Văn A" autocomplete="off" required></label>
        <label class="toh-field"><span>Ngành học ${REQ}</span><select name="major" required>${MAJORS.map((m) => `<option value="${esc(m)}">${esc(m)}</option>`).join('')}</select></label>
        <div class="toh-row2">
          <label class="toh-field"><span>Năm nhập học ${REQ}</span><select name="year_admitted" required>${years.map((y) => `<option value="${y}"${y === thisYear ? ' selected' : ''}>${y}</option>`).join('')}</select></label>
          <label class="toh-field">Khóa<input name="cohort" disabled aria-label="Khóa (tự động theo năm nhập học)"></label>
        </div>
        <label class="toh-field"><span>Lớp ${REQ}</span><select name="academic_class" required></select></label>
        <p class="toh-info__note">Mật khẩu mặc định của tài khoản mới là <strong>${DEFAULT_PASSWORD}</strong>.</p>
        <p class="toh-formerr" data-err role="alert"></p>`;
      const field = (name) => body.querySelector(`[name="${name}"]`);
      const syncCohort = () => {
        const cohort = Number(field('year_admitted').value) - COHORT_OFFSET;
        field('cohort').value = 'K' + cohort;
        // Chỉ gợi ý các lớp thuộc khóa này (mã lớp bắt đầu bằng số khóa, ví dụ 65.CNTT-1).
        const matching = classes.filter((c) => (state.classCohort[c] ?? parseInt(c, 10)) === cohort);
        const list = matching.length ? matching : classes;
        const hint = matching.length ? 'Chọn lớp' : `Chưa có lớp khóa K${cohort} - chọn lớp khác`;
        field('academic_class').innerHTML = `<option value="">${esc(hint)}</option>` + list.map((c) => `<option value="${esc(c)}">${esc(c)}</option>`).join('');
      };
      field('year_admitted').addEventListener('change', syncCohort);
      syncCohort();
      restrictCode(field('student_id'));
      restrictName(field('name'));
      window.UIDialogs.open({ title: 'Thêm sinh viên', body, actions: [
        { label: 'Hủy', variant: 'outline' },
        { label: 'Tạo tài khoản', onClick: async () => {
          clearFieldErrors(body);
          const code = field('student_id').value.trim(), fullName = field('name').value.trim().replace(/\s+/g, ' ');
          const errors = {};
          if (!code) errors.student_id = 'Vui lòng nhập mã sinh viên.';
          else if (code.length < 3) errors.student_id = 'Mã sinh viên phải có ít nhất 3 ký tự.';
          if (!fullName) errors.name = 'Vui lòng nhập họ và tên.';
          else if (!NAME_RE.test(fullName)) errors.name = ERRORS.INVALID_NAME;
          if (!field('major').value) errors.major = 'Vui lòng chọn ngành học.';
          if (!field('year_admitted').value) errors.year_admitted = 'Vui lòng chọn năm nhập học.';
          if (!field('academic_class').value) errors.academic_class = 'Vui lòng chọn lớp.';
          if (Object.keys(errors).length) {
            Object.entries(errors).forEach(([name, message]) => setFieldError(body, name, message));
            body.querySelector(`[name="${Object.keys(errors)[0]}"]`).focus();
            return false;
          }
          try {
            const created = await api('/students', { method: 'POST', body: JSON.stringify({
              student_id: code, name: fullName, major: field('major').value,
              year_admitted: Number(field('year_admitted').value), academic_class: field('academic_class').value }) });
            await load();
            setTimeout(() => window.UIDialogs.alert(`Đã tạo tài khoản ${created.username} (${created.name}), ${created.major}, khóa K${created.cohort}, lớp ${created.academic_class}. Mật khẩu mặc định: ${created.password}`, 'Tạo tài khoản thành công'), 0);
          } catch (err) {
            showServerError(body, err, { INVALID_USERNAME: 'student_id', ACCOUNT_EXISTS: 'student_id', STUDENT_EXISTS: 'student_id',
              INVALID_NAME: 'name', NAME_REQUIRED: 'name', INVALID_MAJOR: 'major', INVALID_YEAR: 'year_admitted', INVALID_CLASS_CODE: 'academic_class' });
            return false;
          }
        } },
      ] });
      autoClearErrors(body);
      field('student_id').focus();
    }

    $('[data-ac-search]').addEventListener('input', render);
    $('[data-ac-filter]').addEventListener('change', render);
    $('[data-ac-add]').addEventListener('click', openAdd);
    $('[data-ac-rows]').addEventListener('click', async (e) => {
      const button = e.target.closest('[data-act]');
      if (button) {
        e.stopPropagation();
        const id = button.dataset.id;
        if (button.dataset.act === 'create') {
          const ok = await window.UIDialogs.confirm({ title: 'Tạo tài khoản?', message: `Tạo tài khoản đăng nhập cho sinh viên ${id} với mật khẩu mặc định ${DEFAULT_PASSWORD}.`, confirmLabel: 'Tạo tài khoản' });
          return ok && createExisting(id);
        }
        if (button.dataset.act === 'info') return showInfo(id, load);
        return toggleLock(id, button.dataset.act, load);
      }
      const row = e.target.closest('[data-row-open]');
      if (row) showInfo(row.dataset.rowOpen, load);
    });
    load().catch((err) => { $('[data-ac-summary]').textContent = err.message; });
  }

  // =============== Cố vấn / Phòng đào tạo ===============
  function initStaff(role) {
    const state = { accounts: [], units: [] };
    const hasUnit = role === 'advisor';
    const titles = { advisor: 'Thêm cố vấn học tập', training_office: 'Thêm tài khoản Phòng đào tạo' };

    function render() {
      const query = $('[data-sf-search]').value.trim().toLowerCase();
      const rows = state.accounts.filter((a) => !query || a.username.toLowerCase().includes(query) || String(a.name).toLowerCase().includes(query));
      $('[data-sf-rows]').innerHTML = rows.map((a, i) => `<tr data-row-open="${esc(a.username)}"><td class="col-stt">${i + 1}</td><td>${esc(a.username)}</td><td>${esc(a.name)}</td>
        ${hasUnit ? `<td>${a.unit ? `<span class="toh-unit toh-unit--${a.unit.color % 8}">${esc(a.unit.name)}</span>` : '—'}</td>` : ''}
        <td>${badge(a.status === 'disabled' ? 'disabled' : 'active')}</td>
        <td class="ui-table__actions"><span class="toh-actions">${iconBtn('info', a.username, 'eye', 'Xem thông tin', 'toh-iconbtn--primary')}${lockBtn(a.status === 'disabled', a.username)}</span></td></tr>`).join('')
        || `<tr><td colspan="${hasUnit ? 6 : 5}" class="ui-table__empty">Chưa có tài khoản nào.</td></tr>`;
      $('[data-sf-summary]').textContent = `Hiển thị ${rows.length} / ${state.accounts.length}`;
      icons();
    }
    async function load() { const data = await api('/staff-accounts/' + role); state.accounts = data.accounts; state.units = data.units || []; render(); }

    function openAdd() {
      const body = document.createElement('div');
      body.className = 'toh-formgrid';
      body.innerHTML = `
        <label class="toh-field"><span>Mã đăng nhập ${REQ}</span><input name="username" maxlength="64" placeholder="Ví dụ: CV01" autocomplete="off" required></label>
        <label class="toh-field"><span>Họ và tên ${REQ}</span><input name="name" maxlength="120" placeholder="Nguyễn Văn A" autocomplete="off" required></label>
        ${hasUnit ? `<label class="toh-field"><span>Đơn vị ${REQ}</span><select name="unit_id" required><option value="">Chọn khoa/trường</option>${state.units.map((u) => `<option value="${esc(u.id)}">${esc(u.name)}</option>`).join('')}</select></label>${state.units.length ? '' : '<p class="toh-field__err" role="alert">Chưa tải được danh sách khoa/trường. Hãy khởi động lại máy chủ rồi tải lại trang (Ctrl+F5).</p>'}` : ''}
        <p class="toh-info__note">Mật khẩu mặc định của tài khoản mới là <strong>${DEFAULT_PASSWORD}</strong>.</p>
        <p class="toh-formerr" data-err role="alert"></p>`;
      const field = (name) => body.querySelector(`[name="${name}"]`);
      restrictCode(field('username'));
      restrictName(field('name'));
      window.UIDialogs.open({ title: titles[role], body, actions: [
        { label: 'Hủy', variant: 'outline' },
        { label: 'Tạo tài khoản', onClick: async () => {
          clearFieldErrors(body);
          const code = field('username').value.trim(), fullName = field('name').value.trim().replace(/\s+/g, ' ');
          const errors = {};
          if (!code) errors.username = 'Vui lòng nhập mã đăng nhập.';
          else if (code.length < 3) errors.username = 'Mã đăng nhập phải có ít nhất 3 ký tự.';
          if (!fullName) errors.name = 'Vui lòng nhập họ và tên.';
          else if (!NAME_RE.test(fullName)) errors.name = ERRORS.INVALID_NAME;
          if (hasUnit && !field('unit_id').value) errors.unit_id = ERRORS.UNIT_REQUIRED;
          if (Object.keys(errors).length) {
            Object.entries(errors).forEach(([name, message]) => setFieldError(body, name, message));
            body.querySelector(`[name="${Object.keys(errors)[0]}"]`).focus();
            return false;
          }
          try {
            const created = await api('/staff-accounts/' + role, { method: 'POST', body: JSON.stringify({
              username: code, name: fullName, ...(hasUnit ? { unit_id: field('unit_id').value } : {}) }) });
            await load();
            setTimeout(() => window.UIDialogs.alert(`Đã tạo tài khoản ${created.username} (${created.name}). Mật khẩu mặc định: ${created.password}`, 'Tạo tài khoản thành công'), 0);
          } catch (err) {
            showServerError(body, err, { INVALID_USERNAME: 'username', ACCOUNT_EXISTS: 'username', INVALID_NAME: 'name',
              NAME_REQUIRED: 'name', UNIT_REQUIRED: 'unit_id', UNIT_NOT_FOUND: 'unit_id' });
            return false;
          }
        } },
      ] });
      autoClearErrors(body);
      field('username').focus();
    }

    $('[data-sf-search]').addEventListener('input', render);
    $('[data-sf-add]').addEventListener('click', openAdd);
    $('[data-sf-rows]').addEventListener('click', (e) => {
      const button = e.target.closest('[data-act]');
      if (button) {
        e.stopPropagation();
        return button.dataset.act === 'info' ? showInfo(button.dataset.id, load) : toggleLock(button.dataset.id, button.dataset.act, load);
      }
      const row = e.target.closest('[data-row-open]');
      if (row) showInfo(row.dataset.rowOpen, load);
    });
    load().catch((err) => { $('[data-sf-summary]').textContent = err.message; });
  }

  // =============== Lớp hành chính ===============
  function initClasses() {
    const state = { classes: [], units: [], cohorts: [] };
    const cohortOptions = (selected) => `<option value="">Chọn khóa</option>${state.cohorts.map((k) => `<option value="${k}"${Number(selected) === k ? ' selected' : ''}>Khóa ${k}</option>`).join('')}`;
    const UNIT_COLORS = 8; // khớp số lớp .toh-unit--N trong CSS
    const unitBadge = (unit) => {
      const color = (unit.color ?? 0) % UNIT_COLORS;
      return `<span class="toh-unit toh-unit--${color}">${esc(unit.path)}</span>`;
    };
    function render() {
      const query = $('[data-cl-search]').value.trim().toLowerCase();
      const rows = state.classes.filter((c) => !query || [c.academic_class, c.cohort ? 'K' + c.cohort : '', c.unit?.path, c.program?.program_id, c.program?.name]
        .some((v) => String(v ?? '').toLowerCase().includes(query)));
      $('[data-cl-rows]').innerHTML = rows.map((c, i) => `<tr><td class="col-stt">${i + 1}</td><td>${esc(c.academic_class)}${c.locked ? ' <span class="ui-badge ui-badge--danger ui-badge--dot">Đã khóa</span>' : ''}</td>
        <td>${c.cohort ? 'K' + c.cohort : '—'}</td>
        <td>${c.unit ? unitBadge(c.unit) : '<span class="ui-badge ui-badge--warning">Chưa có đơn vị</span>'}</td>
        <td>${c.program ? esc(c.program.program_id + (c.program.name ? ' - ' + c.program.name : '')) : '<span class="ui-badge ui-badge--neutral">Chưa gán</span>'}</td>
        <td>${c.student_count}</td>
        <td class="ui-table__actions"><span class="toh-actions">${iconBtn('edit', c.academic_class, 'pencil', c.registered ? 'Sửa lớp' : 'Gán khoa/trường', 'toh-iconbtn--primary')}${c.registered ? (c.locked
          ? iconBtn('unlock', c.academic_class, 'lock-open', 'Mở khóa lớp', 'toh-iconbtn--ok') : iconBtn('lock', c.academic_class, 'lock', 'Khóa lớp', 'toh-iconbtn--danger'))
          + iconBtn('delete', c.academic_class, 'trash-2', 'Xóa lớp', 'toh-iconbtn--danger') : ''}</span></td></tr>`).join('')
        || '<tr><td colspan="7" class="ui-table__empty">Chưa có lớp nào.</td></tr>';
      $('[data-cl-summary]').textContent = `Hiển thị ${rows.length} / ${state.classes.length} lớp`;
      icons();
    }
    async function load() { const data = await api('/classes'); state.classes = data.classes; state.units = data.units; state.cohorts = data.cohorts?.length ? data.cohorts : Array.from({ length: new Date().getFullYear() - COHORT_OFFSET - 59 }, (_, i) => new Date().getFullYear() - COHORT_OFFSET + 1 - i); render(); }

    function openEdit(code) {
      const current = state.classes.find((c) => c.academic_class === code);
      const body = document.createElement('div');
      body.className = 'toh-formgrid';
      body.innerHTML = `
        <label class="toh-field">Mã lớp<input value="${esc(code)}" disabled></label>
        <label class="toh-field"><span>Khóa ${REQ}</span><select name="cohort" required>${cohortOptions(current?.cohort)}</select></label>
        <label class="toh-field"><span>Khoa/Trường quản lý ${REQ}</span><select name="unit_id" required>
          <option value="">Chọn khoa/trường</option>${state.units.map((u) => `<option value="${esc(u.id)}"${current?.unit?.id === u.id ? ' selected' : ''}>${esc(u.path)}</option>`).join('')}</select></label>
        <p class="toh-formerr" data-err role="alert"></p>`;
      window.UIDialogs.open({ title: 'Sửa lớp hành chính', body, actions: [
        { label: 'Hủy', variant: 'outline' },
        { label: 'Lưu', onClick: async () => {
          clearFieldErrors(body);
          const unit = body.querySelector('[name="unit_id"]').value;
          const cohort = body.querySelector('[name="cohort"]').value;
          if (!cohort) { setFieldError(body, 'cohort', ERRORS.COHORT_REQUIRED); return false; }
          if (!unit) { setFieldError(body, 'unit_id', ERRORS.UNIT_REQUIRED); return false; }
          try { await api('/classes/' + encodeURIComponent(code), { method: 'PUT', body: JSON.stringify({ unit_id: unit, cohort }) }); await load(); }
          catch (err) { showServerError(body, err, { INVALID_COHORT: 'cohort', UNIT_REQUIRED: 'unit_id', UNIT_NOT_FOUND: 'unit_id', UNIT_NOT_ALLOWED: 'unit_id' }); return false; }
        } },
      ] });
      autoClearErrors(body);
    }

    function openAdd() {
      const body = document.createElement('div');
      body.className = 'toh-formgrid';
      body.innerHTML = `
        <label class="toh-field"><span>Mã lớp ${REQ}</span><input name="academic_class" maxlength="32" placeholder="Ví dụ: 65.CNTT-1" autocomplete="off" required></label>
        <label class="toh-field"><span>Khóa ${REQ}</span><select name="cohort" required>${cohortOptions()}</select></label>
        <label class="toh-field"><span>Khoa/Trường quản lý ${REQ}</span><select name="unit_id" required>
          <option value="">Chọn khoa/trường</option>${state.units.map((u) => `<option value="${esc(u.id)}">${esc(u.path)}</option>`).join('')}</select></label>
        <p class="toh-info__note">Chương trình đào tạo của lớp do Phòng đào tạo gán; mỗi lớp chỉ theo một chương trình.</p>
        <p class="toh-formerr" data-err role="alert"></p>`;
      const field = (name) => body.querySelector(`[name="${name}"]`);
      // Mã lớp bắt đầu bằng số khóa (65.CNTT-1) thì tự chọn khóa tương ứng.
      field('academic_class').addEventListener('input', () => {
        const match = /^(\d{2})\./.exec(field('academic_class').value);
        if (match && state.cohorts.includes(Number(match[1]))) field('cohort').value = match[1];
      });
      window.UIDialogs.open({ title: 'Thêm lớp hành chính', body, actions: [
        { label: 'Hủy', variant: 'outline' },
        { label: 'Tạo lớp', onClick: async () => {
          clearFieldErrors(body);
          const code = field('academic_class').value.trim(), unit = field('unit_id').value, cohort = field('cohort').value;
          const errors = {};
          if (!cohort) errors.cohort = ERRORS.COHORT_REQUIRED;
          if (!code) errors.academic_class = 'Vui lòng nhập mã lớp.';
          else if (!/^[0-9A-Za-z][0-9A-Za-z._\- ]{1,31}$/.test(code)) errors.academic_class = ERRORS.INVALID_CLASS_CODE;
          if (!unit) errors.unit_id = ERRORS.UNIT_REQUIRED;
          if (Object.keys(errors).length) {
            Object.entries(errors).forEach(([name, message]) => setFieldError(body, name, message));
            field(Object.keys(errors)[0]).focus();
            return false;
          }
          try {
            await api('/classes', { method: 'POST', body: JSON.stringify({ academic_class: code, unit_id: unit, cohort }) });
            await load();
          } catch (err) {
            showServerError(body, err, { INVALID_CLASS_CODE: 'academic_class', CLASS_EXISTS: 'academic_class', INVALID_COHORT: 'cohort', COHORT_REQUIRED: 'cohort',
              UNIT_REQUIRED: 'unit_id', UNIT_NOT_FOUND: 'unit_id', UNIT_NOT_ALLOWED: 'unit_id' });
            return false;
          }
        } },
      ] });
      autoClearErrors(body);
      field('academic_class').focus();
    }

    $('[data-cl-search]').addEventListener('input', render);
    $('[data-cl-add]').addEventListener('click', openAdd);
    $('[data-cl-rows]').addEventListener('click', async (e) => {
      const button = e.target.closest('[data-act]');
      if (!button) return;
      const code = button.dataset.id, act = button.dataset.act;
      if (act === 'edit') return openEdit(code);
      if (act === 'lock' || act === 'unlock') {
        const lock = act === 'lock';
        const sure = await window.UIDialogs.confirm({ title: lock ? 'Khóa lớp?' : 'Mở khóa lớp?', confirmLabel: lock ? 'Khóa lớp' : 'Mở khóa', danger: lock,
          message: lock ? `Lớp ${code} sẽ không nhận thêm sinh viên và không đổi được chương trình đào tạo cho tới khi mở khóa.` : `Lớp ${code} sẽ hoạt động lại bình thường.` });
        if (!sure) return;
        try { await api('/classes/' + encodeURIComponent(code) + '/status', { method: 'PUT', body: JSON.stringify({ locked: lock }) }); await load(); } catch (err) { fail(err); }
        return;
      }
      const ok = await window.UIDialogs.confirm({ title: 'Xóa lớp?', message: `Xóa lớp ${code} khỏi danh mục lớp hành chính?`, confirmLabel: 'Xóa lớp', danger: true });
      if (!ok) return;
      try { await api('/classes/' + encodeURIComponent(code), { method: 'DELETE' }); await load(); } catch (err) { fail(err); }
    });
    load().catch((err) => { $('[data-cl-summary]').textContent = err.message; });
  }

  if (root.dataset.section === 'students') initStudents();
  else if (root.dataset.section === 'classes') initClasses();
  else initStaff(root.dataset.staffRole);
})();
