/**
 * Nhập khung CTĐT theo khối kiến thức:
 *   I. Giáo dục tổng quát: I.1 … I.4 ; II. Giáo dục chuyên nghiệp: II.1 … II.3
 * Mỗi khối có học phần bắt buộc và (nếu có) học phần tự chọn với X phải tích lũy.
 * Khối II.2 có phần chung của ngành và phần riêng từng chuyên ngành (mỗi phần có X riêng).
 * Bắt buộc/tự chọn là của CTĐT này. Tổng ở đây chỉ là xem trước: máy chủ tính lại và lưu vào ontology.
 * Quy tắc: mỗi mã học phần chỉ xuất hiện đúng 1 lần trong một CTĐT.
 * Tiên quyết/song hành cũng là của (CTĐT, học phần): theo danh mục (mặc định), không có, hoặc danh sách riêng.
 */
(() => {
  'use strict';
  const MAX_SEMESTERS = 12;
  const SPEC_BLOCK = 'II.2';
  // Chỉ chọn chuyên ngành khi ngành của CTĐT có chuyên ngành (Major hasSpecialization).
  const hasSpecs = () => editor.specs.length > 0;
  const NON_CREDIT_BLOCKS = new Set(['I.4']);
  const DEFAULT_BLOCKS = [
    { block: 'I.1', name: 'Xã hội, Nhân văn và Nghệ thuật', part: 'I' },
    { block: 'I.2', name: 'Toán, Tin học, Tự nhiên, Công nghệ và Môi trường', part: 'I' },
    { block: 'I.3', name: 'Ngoại ngữ', part: 'I' },
    { block: 'I.4', name: 'Thể chất và Quốc phòng – An ninh', part: 'I' },
    { block: 'II.1', name: 'Cơ sở ngành', part: 'II' },
    { block: 'II.2', name: 'Ngành', part: 'II' },
    { block: 'II.3', name: 'Tốt nghiệp', part: 'II' },
  ];
  const PARTS = { I: 'I. Giáo dục tổng quát', II: 'II. Giáo dục chuyên nghiệp' };
  // Gợi ý khối theo loại học phần trong danh mục (Phòng Đào tạo vẫn đổi được).

  const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const fmt = (n) => (Math.round(Number(n || 0) * 10) / 10).toString();
  const sectionId = (block, spec) => block.replace('.', '_') + (spec ? `_${spec}` : '');
  const defaultUnit = (block) => (NON_CREDIT_BLOCKS.has(block) ? 'courses' : 'credits');

  let catalogPromise = null;
  function loadCatalog() {
    if (!catalogPromise) {
      catalogPromise = fetch('/api/training-office/courses', { headers: { 'Content-Type': 'application/json' } })
        .then((r) => r.json())
        .then((p) => { if (!p.success) throw new Error(p.error || 'Không tải được danh mục học phần.'); return p.data; })
        .catch((err) => { catalogPromise = null; throw err; });
    }
    return catalogPromise;
  }

  const editor = { root: null, rows: [], requirements: {}, blocks: DEFAULT_BLOCKS, specs: [], catalog: new Map(), dirty: false,
    expanded: new Set(), drafts: new Map(), maxSemesters: MAX_SEMESTERS, readonly: false };
  let uidSeq = 0;   // định danh dòng: một học phần có thể nằm ở nhiều chuyên ngành nên mã không đủ phân biệt
  // Trang xem (readonly) không có cột ⚙ ở cuối bảng.
  const tailCell = () => (editor.readonly ? '' : '<td></td>');
  const tailCols = () => (editor.readonly ? 0 : 1);
  const RELATIONS = { prerequisite: { short: 'TQ', label: 'Tiên quyết', none: 'Không có tiên quyết' },
                      corequisite: { short: 'SH', label: 'Song hành', none: 'Không có song hành' } };
  const parseCodes = (text) => [...new Set(String(text || '').toUpperCase().split(/[\s,;]+/).filter(Boolean))];
  /** Quan hệ chung trong danh mục: ưu tiên dữ liệu máy chủ trả cho CTĐT, sau đó danh mục học phần. */
  const catalogRelation = (row, rel) => row[rel === 'prerequisite' ? 'catalogPrereqs' : 'catalogCoreqs']
    || editor.catalog.get(row.code)?.[rel === 'prerequisite' ? 'prerequisites' : 'corequisites'] || [];
  const effectiveRelation = (row, rel) => (row[rel].mode === 'catalog' ? catalogRelation(row, rel) : row[rel].mode === 'none' ? [] : row[rel].codes);
  // Tín chỉ trong khung CTĐT: GDTC, GDQP-AN, Nhập môn ngành có 0 TC trong ontology nhưng hiển thị theo TC vốn có.
  const courseCredits = (c) => Number(c?.program_credits ?? c?.credits ?? 0);
  const credits = (code) => courseCredits(editor.catalog.get(code));
  const specName = (id) => editor.specs.find((s) => s.id === id)?.name || id;
  const blockName = (b) => editor.blocks.find((x) => x.block === b)?.name || b;
  const touch = () => { editor.dirty = true; render(); editor.root?.dispatchEvent(new CustomEvent('pc:change', { bubbles: true })); };

  function defaultKind(code) {
    const course = editor.catalog.get(code);
    return course && course.course_type === 'ElectiveCourse' ? 'elective' : 'required';
  }

  /** Gom học phần thành các phần (khối, chuyên ngành) và tính tổng như máy chủ. */
  function sections() {
    const map = new Map();
    editor.rows.forEach((row) => {
      const id = sectionId(row.block, row.spec);
      if (!map.has(id)) map.set(id, { id, block: row.block, spec: row.spec, required: [], elective: [] });
      map.get(id)[row.kind === 'elective' ? 'elective' : 'required'].push(row);
    });
    return [...map.values()].map((s) => {
      const req = editor.requirements[s.id] || {};
      const unit = req.unit || defaultUnit(s.block);
      const optionCredits = s.elective.reduce((sum, r) => sum + credits(r.code), 0);
      return { ...s, unit, x: s.elective.length ? req.x : null, requiredCredits: s.required.reduce((sum, r) => sum + credits(r.code), 0),
        optionCredits, available: unit === 'courses' ? s.elective.length : optionCredits };
    });
  }

  function totals(secs) {
    let common = 0; const bySpec = {};
    secs.forEach((s) => {
      if (NON_CREDIT_BLOCKS.has(s.block)) return;
      const value = s.requiredCredits + (s.unit === 'credits' && s.x > 0 ? Number(s.x) : 0);
      if (s.spec) bySpec[s.spec] = (bySpec[s.spec] || 0) + value; else common += value;
    });
    const specTotals = Object.entries(bySpec).map(([spec, v]) => ({ spec, total: common + v }));
    const total = specTotals.length ? Math.max(...specTotals.map((s) => s.total)) : common;
    return { common, total, specTotals };
  }

  // Số học kỳ = 2 × thời gian đào tạo của CTĐT (nếu có); học phần đang ở học kỳ lớn hơn vẫn hiện để sửa.
  const semOptions = (sel) => Array.from({ length: Math.max(editor.maxSemesters, sel || 0) }, (_, i) => i + 1)
    .map((n) => `<option value="${n}" ${n === sel ? 'selected' : ''}>HK ${n}</option>`).join('');
  const blockOptions = (sel) => editor.blocks.map((b) => `<option value="${b.block}" ${b.block === sel ? 'selected' : ''}>${b.block} ${esc(b.name)}</option>`).join('');
  const specOptions = (sel) => `<option value="">Chung của ngành</option>` +
    editor.specs.map((s) => `<option value="${esc(s.id)}" ${s.id === sel ? 'selected' : ''}>CN ${esc(s.name)}</option>`).join('');

  // ---------- Hiển thị theo mẫu văn bản CTĐT ----------
  // Bảng học phần: TT | Mã HP | Tên | Số TC | HP tiên quyết | HP song hành | 1..N (học kỳ) | ⚙
  // Tiên quyết/song hành ghi bằng số TT của học phần trong bảng (học phần ngoài CTĐT ghi mã).
  // Ô không có giá trị ghi 0 (không dùng dấu "-").
  const pct = (v, total) => (total > 0 && v > 0 ? (Math.round((v / total) * 10000) / 100).toFixed(2) : '0').replace('.', ',');
  const dash = (v) => (v > 0 ? fmt(v) : '0');
  const semCount = () => Math.max(editor.maxSemesters === MAX_SEMESTERS ? 8 : editor.maxSemesters,
    ...editor.rows.map((r) => r.semester));
  const counted = (r) => !NON_CREDIT_BLOCKS.has(r.block) && !r.spec;

  /** Giá trị (bắt buộc, tự chọn X theo TC) của một phần; I.4 tính riêng (không cộng vào tổng). */
  const sectionValue = (s) => ({ req: s.requiredCredits, ele: s.unit === 'credits' && s.x > 0 ? Number(s.x) : 0 });

  /** Mỗi khối: phần chung + chuyên ngành có tổng lớn nhất (giống cách máy chủ tính tổng CTĐT). */
  function blockValue(secs) {
    const common = secs.filter((s) => !s.spec).map(sectionValue).reduce((a, v) => ({ req: a.req + v.req, ele: a.ele + v.ele }), { req: 0, ele: 0 });
    const specs = secs.filter((s) => s.spec).map((s) => ({ spec: s.spec, ...sectionValue(s) }));
    const widest = specs.reduce((best, v) => (!best || v.req + v.ele > best.req + best.ele ? v : best), null);
    return { req: common.req + (widest?.req || 0), ele: common.ele + (widest?.ele || 0), specs };
  }

  function overviewTable(secs, total) {
    const used = editor.blocks.filter((b) => secs.some((s) => s.block === b.block));
    if (!used.length) return '<p class="pc-muted">Chưa có học phần nào trong khung.</p>';
    const line = (tt, label, v, cls = '') => `<tr class="${cls}"><td>${tt}</td><td>${label}</td><td>${dash(v.req + v.ele)}</td><td>${pct(v.req + v.ele, total)}</td>
      <td>${dash(v.req)}</td><td>${pct(v.req, total)}</td><td>${dash(v.ele)}</td><td>${pct(v.ele, total)}</td></tr>`;
    let body = ''; const sum = { req: 0, ele: 0 };
    Object.entries(PARTS).forEach(([part, title]) => {
      const blocks = used.filter((b) => b.part === part);
      if (!blocks.length) return;
      const partValue = { req: 0, ele: 0 }; let rows = '';
      blocks.forEach((b, i) => {
        const bsecs = secs.filter((s) => s.block === b.block);
        const v = blockValue(bsecs);
        if (NON_CREDIT_BLOCKS.has(b.block)) {
          const courseX = bsecs.filter((s) => s.unit === 'courses' && s.x > 0).reduce((n, s) => n + Number(s.x), 0);
          rows += `<tr class="pc-ov-noncredit"><td>${i + 1}</td><td>${esc(b.name)}</td><td>${dash(v.req + v.ele)}${courseX ? ` + ${courseX} HP` : ''}</td>
            <td colspan="5" class="pc-muted">Không tính vào tổng tín chỉ CTĐT</td></tr>`;
          return;
        }
        partValue.req += v.req; partValue.ele += v.ele;
        rows += line(i + 1, esc(b.name), v);
        v.specs.forEach((sp) => { rows += line('', `<span class="pc-ov-spec">– CN ${esc(specName(sp.spec))}</span>`, sp, 'pc-ov-sub'); });
      });
      sum.req += partValue.req; sum.ele += partValue.ele;
      body += line(part, `<b>${esc(title.replace(/^[IV]+\.\s*/, ''))}</b>`, partValue, 'pc-ov-part') + rows;
    });
    body += line('', '<b>Tổng cộng</b>', sum, 'pc-ov-total');
    return `<table class="pc-ov" data-pagination="off"><thead><tr><th>TT</th><th>Cấu trúc chương trình</th><th>Tổng</th><th>Tỷ lệ %</th>
      <th>Kiến thức bắt buộc</th><th>Tỷ lệ %</th><th>Kiến thức tự chọn</th><th>Tỷ lệ %</th></tr></thead><tbody>${body}</tbody></table>`;
  }

  /** Thứ tự hiển thị (khối → phần chung/chuyên ngành → bắt buộc/tự chọn → mã học phần) và số TT của từng học phần. */
  function orderedSections(secs) {
    const order = [];
    editor.blocks.forEach((b) => {
      secs.filter((s) => s.block === b.block)
        .sort((x, y) => (x.spec ? 1 : 0) - (y.spec ? 1 : 0) || String(specName(x.spec)).localeCompare(String(specName(y.spec))))
        .forEach((s) => order.push(s));
    });
    const byCode = (a, b) => a.code.localeCompare(b.code, undefined, { numeric: true });
    const tt = new Map(); let n = 0;
    order.forEach((s) => { [...s.required].sort(byCode).forEach((r) => tt.set(r.code, ++n)); [...s.elective].sort(byCode).forEach((r) => tt.set(r.code, ++n)); });
    return { order, tt, byCode };
  }

  function relationCell(row, rel, tt) {
    const codes = effectiveRelation(row, rel);
    // Số TT tăng dần trước, mã học phần ngoài CTĐT (không có TT) xếp sau theo mã.
    const nums = codes.filter((c) => tt.has(c)).map((c) => tt.get(c)).sort((a, b) => a - b);
    const others = codes.filter((c) => !tt.has(c)).sort();
    const text = [...nums, ...others].join(', ');
    const mode = row[rel].mode;
    const title = `${RELATIONS[rel].label}: ${codes.length ? codes.join(', ') : 'không có'} (${mode === 'catalog' ? 'theo danh mục' : mode === 'none' ? 'bỏ trong CTĐT này' : 'riêng của CTĐT này'})`;
    return `<td class="pc-t-rel ${mode !== 'catalog' ? 'is-override' : ''}" title="${esc(title)}">${esc(text)}${mode !== 'catalog' ? '<sup>*</sup>' : ''}</td>`;
  }

  function semesterSums(rows, n) {
    const sums = Array(n).fill(0);
    rows.forEach((r) => { if (r.semester <= n) sums[r.semester - 1] += credits(r.code); });
    return sums;
  }

  /** Tự chọn: mỗi học kỳ ghi tín chỉ của MỘT học phần (sinh viên chọn một trong các học phần xếp ở kỳ đó), không cộng dồn các học phần. */
  function electiveSemesterCredits(rows, n) {
    const best = Array(n).fill(0);
    rows.forEach((r) => { if (r.semester <= n) best[r.semester - 1] = Math.max(best[r.semester - 1], credits(r.code)); });
    return best;
  }

  function courseRow(row, tt, n) {
    const c = editor.catalog.get(row.code) || {};
    const cells = Array.from({ length: n }, (_, i) => i + 1).map((sem) => (sem === row.semester
      ? `<td class="pc-t-sem is-on">${fmt(courseCredits(c))}</td>` : '<td class="pc-t-sem"></td>')).join('');
    const open = editor.expanded.has(row.uid);
    return `<tr class="pc-t-course${open ? ' is-expanded' : ''}" data-pc-row="${row.uid}">
      <td class="pc-t-tt">${tt.get(row.code)}</td><td class="pc-t-code">${esc(row.code)}</td><td class="pc-t-name">${esc(c.name || '')}</td>
      <td class="pc-t-num">${fmt(courseCredits(c))}</td>${relationCell(row, 'prerequisite', tt)}${relationCell(row, 'corequisite', tt)}${cells}
      ${editor.readonly ? '' : `<td class="pc-t-act"><button type="button" class="pc-gear ${open ? 'is-open' : ''}" data-pc-rel-toggle title="Thiết lập học phần">⚙</button></td>`}
    </tr>${open ? settingsRow(editor.drafts.get(row.uid) || row, n) : ''}`;
  }

  function relationEditor(row, rel) {
    const r = RELATIONS[rel];
    const catalog = catalogRelation(row, rel);
    const mode = row[rel].mode;
    return `<label class="pc-set"><span>${r.label}</span>
      <select class="to-select-course" data-pc-rel-mode="${rel}">
        <option value="catalog" ${mode === 'catalog' ? 'selected' : ''}>Theo danh mục${catalog.length ? ` (${esc(catalog.join(', '))})` : ' (không có)'}</option>
        <option value="none" ${mode === 'none' ? 'selected' : ''}>${r.none} trong CTĐT này</option>
        <option value="custom" ${mode === 'custom' ? 'selected' : ''}>Danh sách riêng của CTĐT này</option>
      </select>
      ${mode === 'custom' ? `<input class="to-select-course" type="text" list="pc-course-list" data-pc-rel-codes="${rel}"
          value="${esc(row[rel].codes.join(', '))}" placeholder="Mã học phần, cách nhau bởi dấu phẩy">` : ''}
    </label>`;
  }

  /* Ô ⚙ sửa trên bản nháp: chỉ áp vào khung (học phần mới đổi khối/học kỳ) khi bấm Xác nhận. */
  const cloneRow = (row) => ({ ...row, prerequisite: { ...row.prerequisite, codes: [...row.prerequisite.codes] },
    corequisite: { ...row.corequisite, codes: [...row.corequisite.codes] } });
  const DRAFT_FIELDS = ['block', 'spec', 'kind', 'semester', 'prerequisite', 'corequisite'];
  function draftChanged(draft) {
    const row = editor.rows.find((r) => r.uid === draft.uid);
    return Boolean(row) && DRAFT_FIELDS.some((k) => JSON.stringify(row[k]) !== JSON.stringify(draft[k]));
  }
  function closeSettings(uid) { editor.expanded.delete(uid); editor.drafts.delete(uid); }
  function confirmSettings(uid) {
    const row = editor.rows.find((r) => r.uid === uid);
    const draft = editor.drafts.get(uid);
    const changed = row && draft && draftChanged(draft);
    if (changed) {
      DRAFT_FIELDS.forEach((k) => { row[k] = draft[k]; });
      // Học kỳ và tiên quyết/song hành là của học phần trong CTĐT, không riêng từng chuyên ngành: đồng bộ các dòng cùng mã.
      editor.rows.filter((r) => r.code === row.code && r !== row).forEach((r) => {
        r.semester = row.semester; r.prerequisite = { ...row.prerequisite, codes: [...row.prerequisite.codes] };
        r.corequisite = { ...row.corequisite, codes: [...row.corequisite.codes] };
      });
    }
    closeSettings(uid);
    if (changed) touch(); else render();
  }

  function settingsRow(row, n) {
    const c = editor.catalog.get(row.code) || {};
    return `<tr class="pc-t-settings" data-pc-row="${row.uid}"><td colspan="${7 + n}">
      <div class="pc-set-card">
        <div class="pc-set-head">
          <span class="pc-set-code">${esc(row.code)}</span>
          <strong>${esc(c.name || '')}</strong>
          <span class="pc-set-credit">${fmt(courseCredits(c))} TC</span>
          <button type="button" class="pc-set-close" data-pc-rel-toggle title="Đóng">✕</button>
        </div>
        <div class="pc-set-body">
          <section class="pc-set-box pc-set-box--place">
            <h4>Vị trí trong khung</h4>
            <div class="pc-set-grid">
              <label class="pc-set"><span>Khối kiến thức</span><select class="to-select-course" data-pc-block>${blockOptions(row.block)}</select></label>
              ${row.block === SPEC_BLOCK && (hasSpecs() || row.spec) ? `<label class="pc-set"><span>Chuyên ngành</span><select class="to-select-course" data-pc-spec>${specOptions(row.spec)}</select></label>` : ''}
              <label class="pc-set"><span>Loại trong CTĐT</span><select class="to-select-course" data-pc-kind>
                <option value="required" ${row.kind === 'required' ? 'selected' : ''}>Bắt buộc</option>
                <option value="elective" ${row.kind === 'elective' ? 'selected' : ''}>Tự chọn</option></select></label>
              <label class="pc-set"><span>Học kỳ khuyến nghị</span><select class="to-select-course" data-pc-semester>${semOptions(row.semester)}</select></label>
            </div>
          </section>
          <section class="pc-set-box pc-set-box--rel">
            <h4>Tiên quyết &amp; song hành <small>áp dụng riêng cho CTĐT này</small></h4>
            <div class="pc-set-grid pc-set-grid--rel">${relationEditor(row, 'prerequisite')}${relationEditor(row, 'corequisite')}</div>
          </section>
        </div>
        <div class="pc-set-foot">
          <button type="button" class="pc-remove" data-pc-remove>Bỏ khỏi CTĐT</button>
          <span class="pc-set-hint">Quan hệ chung trong danh mục học phần không đổi.</span>
          ${draftChanged(row) ? '<span class="pc-set-pending">Có thay đổi chưa xác nhận</span>' : ''}
          <button type="button" class="pc-set-btn" data-pc-rel-toggle>Hủy</button>
          <button type="button" class="pc-set-btn pc-set-btn--ok" data-pc-confirm>Xác nhận</button>
        </div>
      </div>
    </td></tr>`;
  }

  /** Ô "chọn X" của nhóm tự chọn: chỉ đọc ở trang xem, có ô nhập ở trang sửa. */
  function electiveControl(s) {
    const unitLabel = s.unit === 'courses' ? 'học phần' : 'TC';
    const over = s.x > s.available;
    return editor.readonly
      ? `<span class="pc-x"> – chọn <b>${s.x > 0 ? `${fmt(s.x)} ${unitLabel}` : '(chưa nhập X)'}</b>
          <small class="pc-muted">/ ${fmt(s.available)} ${unitLabel} được đưa ra</small></span>`
      : `<span class="pc-x"> – chọn
          <input class="to-select-course" type="number" min="${s.unit === 'courses' ? 1 : 0.5}" step="${s.unit === 'courses' ? 1 : 0.5}"
                 data-pc-x="${esc(s.id)}" value="${s.x ?? ''}" placeholder="X">
          <select class="to-select-course" data-pc-unit="${esc(s.id)}">
            <option value="credits" ${s.unit === 'credits' ? 'selected' : ''}>tín chỉ</option>
            <option value="courses" ${s.unit === 'courses' ? 'selected' : ''}>học phần</option>
          </select>
          <small class="${over || !(s.x > 0) ? 'pc-warn' : 'pc-muted'}">/ ${fmt(s.available)} ${unitLabel} được đưa ra</small></span>`;
  }
  const electiveValue = (s) => (s.unit === 'credits' && s.x > 0 ? fmt(s.x) : (s.x > 0 ? `${s.x} HP` : '?'));

  /** Dòng tổng của một nhóm: [TT][Mã][nhãn][tổng TC][tiên quyết][song hành][tổng theo học kỳ]. */
  function summaryRow(cls, label, value, sums, star = false) {
    return `<tr class="${cls}"><td></td><td colspan="2">${label}</td><td class="pc-t-num">${value}</td><td></td><td></td>
        ${sums.map((v) => `<td class="pc-t-sem">${v > 0 ? fmt(v) + (star ? '*' : '') : ''}</td>`).join('')}${tailCell()}</tr>`;
  }

  /** Khối có chuyên ngành (II.2): phần chung như thường, sau đó "Các HP bắt buộc theo chuyên ngành" rồi
   *  "Các HP tự chọn theo chuyên ngành"; dưới mỗi nhóm là từng chuyên ngành với tổng và danh sách học phần. */
  function specializationRows(specs, tt, byCode, n) {
    let html = '';
    const required = specs.filter((s) => s.required.length);
    if (required.length) {
      const top = Math.max(...required.map((s) => s.requiredCredits));
      html += summaryRow('pc-t-specgroup', 'Các HP bắt buộc theo chuyên ngành', fmt(top), Array(n).fill(0));
      required.forEach((s) => {
        html += summaryRow('pc-t-specname', esc(specName(s.spec)), fmt(s.requiredCredits), semesterSums(s.required, n));
        html += [...s.required].sort(byCode).map((r) => courseRow(r, tt, n)).join('');
      });
    }
    const elective = specs.filter((s) => s.elective.length);
    if (elective.length) {
      const credits = elective.filter((s) => s.unit === 'credits' && s.x > 0).map((s) => Number(s.x));
      html += summaryRow('pc-t-specgroup', 'Các HP tự chọn theo chuyên ngành', credits.length ? `${fmt(Math.max(...credits))}*` : '', Array(n).fill(0));
      elective.forEach((s) => {
        const label = `${esc(specName(s.spec))}${electiveControl(s)}`;
        html += summaryRow('pc-t-specname', label, `${electiveValue(s)}*`, electiveSemesterCredits(s.elective, n), true);
        html += [...s.elective].sort(byCode).map((r) => courseRow(r, tt, n)).join('');
      });
    }
    return html;
  }

  function sectionRows(s, tt, byCode, n) {
    const sumRow = (label, rows, value, extra = '', star = false) => {
      const sums = star ? electiveSemesterCredits(rows, n) : semesterSums(rows, n);
      return `<tr class="pc-t-group"><td></td><td colspan="2">${label}${extra}</td><td class="pc-t-num">${value}</td><td></td><td></td>
        ${sums.map((v) => `<td class="pc-t-sem">${v > 0 ? fmt(v) + (star ? '*' : '') : ''}</td>`).join('')}${tailCell()}</tr>`;
    };
    let html = '';
    if (s.required.length) {
      html += sumRow('Các HP bắt buộc', s.required, fmt(s.requiredCredits));
      html += [...s.required].sort(byCode).map((r) => courseRow(r, tt, n)).join('');
    }
    if (s.elective.length) {
      html += sumRow('Các HP tự chọn', s.elective, electiveValue(s), electiveControl(s), true);
      html += [...s.elective].sort(byCode).map((r) => courseRow(r, tt, n)).join('');
    }
    return html;
  }

  function courseTable(secs, t) {
    const n = semCount();
    const { order, tt, byCode } = orderedSections(secs);
    const countedRows = editor.rows.filter(counted);
    const reqSums = semesterSums(countedRows.filter((r) => r.kind === 'required'), n);
    const eleSums = Array(n).fill(0);
    secs.forEach((s) => electiveSemesterCredits(s.elective.filter(counted), n).forEach((v, i) => { eleSums[i] += v; }));
    let body = `<tr class="pc-t-total"><td colspan="3" rowspan="2">TỔNG SỐ TC</td><td rowspan="2" class="pc-t-num">${fmt(t.total)}</td>
        <td colspan="2" class="pc-muted">Bắt buộc</td>${reqSums.map((v) => `<td class="pc-t-sem">${v > 0 ? fmt(v) : '0'}</td>`).join('')}${tailCell()}</tr>
      <tr class="pc-t-total"><td colspan="2" class="pc-muted" title="Tín chỉ tự chọn sinh viên học ở học kỳ này (một học phần trong các học phần tự chọn xếp ở kỳ đó)">Tự chọn*</td>
        ${eleSums.map((v) => `<td class="pc-t-sem">${v > 0 ? fmt(v) + '*' : '0'}</td>`).join('')}${tailCell()}</tr>`;
    Object.entries(PARTS).forEach(([part, title]) => {
      const blocks = editor.blocks.filter((b) => b.part === part);
      const partValue = blocks.filter((b) => !NON_CREDIT_BLOCKS.has(b.block))
        .map((b) => blockValue(secs.filter((s) => s.block === b.block))).reduce((a, v) => a + v.req + v.ele, 0);
      body += `<tr class="pc-t-part"><td>${part}</td><td colspan="2">${esc(title.replace(/^[IV]+\.\s*/, ''))}</td><td class="pc-t-num">${fmt(partValue)}</td><td colspan="${2 + n + tailCols()}"></td></tr>`;
      blocks.forEach((b) => {
        const bsecs = order.filter((s) => s.block === b.block);
        const v = blockValue(bsecs);
        body += `<tr class="pc-t-block"><td>${b.block}</td><td colspan="2">${esc(b.name)}</td>
          <td class="pc-t-num">${bsecs.length ? fmt(v.req + v.ele) : ''}</td><td colspan="${2 + n + tailCols()}">${bsecs.length ? '' : '<small class="pc-muted">Chưa có học phần</small>'}</td></tr>`;
        bsecs.filter((s) => !s.spec).forEach((s) => { body += sectionRows(s, tt, byCode, n); });
        body += specializationRows(bsecs.filter((s) => s.spec), tt, byCode, n);
      });
    });
    const head = Array.from({ length: n }, (_, i) => `<th class="pc-t-sem">${i + 1}</th>`).join('');
    return `<div class="pc-t-wrap"><table class="pc-t" data-pagination="off">
      <thead><tr class="pc-t-h1"><th rowspan="2">TT</th><th rowspan="2">Mã HP</th><th rowspan="2">Tên học phần</th><th rowspan="2">Số tín chỉ</th><th rowspan="2">HP tiên quyết</th><th rowspan="2">HP song hành</th><th colspan="${n}">Phân bố từng học kỳ</th>${editor.readonly ? '' : '<th rowspan="2"></th>'}</tr>
        <tr class="pc-t-h2">${head}</tr></thead>
      <tbody>${body}</tbody></table></div>
      <small class="pc-muted">${editor.readonly ? '' : 'Bấm ⚙ để đổi khối, loại, học kỳ, tiên quyết/song hành hoặc bỏ học phần.'}
        Số ở cột tiên quyết/song hành là TT của học phần trong bảng; dấu * là quy định riêng của CTĐT này.</small>`;
  }

  function render() {
    const root = editor.root; if (!root) return;
    const secs = sections();
    const t = totals(secs);

    root.querySelector('[data-pc-structure]').innerHTML = courseTable(secs, t);
    const overview = root.querySelector('[data-pc-overview]');
    if (overview) overview.innerHTML = overviewTable(secs, t.total);

    if (editor.readonly) return;
    const specSelect = root.querySelector('[data-pc-new-spec]');
    specSelect.hidden = root.querySelector('[data-pc-new-block]').value !== SPEC_BLOCK || !hasSpecs();
  }

  function setError(text) { const el = editor.root?.querySelector('[data-pc-error]'); if (el) el.textContent = text || ''; }

  /* Khi mới vào trang luôn bắt đầu ở khối I.1. Sau đó các ô chọn khối / chuyên ngành / loại / học kỳ
     giữ nguyên lựa chọn của người dùng giữa các lần thêm (kể cả sau khi lưu), không tự nhảy theo học phần vừa chọn. */
  const DEFAULT_BLOCK = 'I.1';

  /* ---- Ô tìm học phần: theo mã hoặc tên, không phân biệt dấu ---- */
  const fold = (v) => String(v || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/đ/gi, 'd').toLowerCase();
  const combo = { open: false, items: [], active: -1 };

  function comboMatches(query) {
    const q = fold(query).trim();
    const tokens = q.split(/\s+/).filter(Boolean);
    const scored = [];
    editor.catalog.forEach((c, code) => {
      if (c.archived) return;
      const fc = fold(code); const fn = fold(c.name);
      let score;
      if (!q) score = 3;
      else if (fc === q) score = 0;
      else if (fc.startsWith(q)) score = 1;
      else if (fc.includes(q)) score = 2;
      else if (tokens.every((t) => fn.includes(t) || fc.includes(t))) score = fn.startsWith(tokens[0]) ? 3 : 4;
      else return;
      scored.push({ score, code, c });
    });
    return scored.sort((a, b) => a.score - b.score || a.code.localeCompare(b.code)).slice(0, 60);
  }

  function comboRender() {
    const root = editor.root;
    const list = root.querySelector('[data-pc-combo-list]');
    const input = root.querySelector('[data-pc-code]');
    if (!list) return;
    list.hidden = !combo.open;
    input.setAttribute('aria-expanded', String(combo.open));
    if (!combo.open) return;
    if (!editor.catalog.size) { list.innerHTML = '<div class="pc-combo__empty">Đang tải danh mục học phần…</div>'; return; }
    if (!combo.items.length) { list.innerHTML = '<div class="pc-combo__empty">Không có học phần nào khớp.</div>'; return; }
    const used = new Map(editor.rows.map((r) => [r.code, r]));
    list.innerHTML = combo.items.map(({ code, c }, i) => {
      const row = used.get(code);
      return `<div class="pc-combo__opt ${i === combo.active ? 'is-active' : ''} ${row ? 'is-used' : ''}" role="option" data-pc-pick="${esc(code)}"
          aria-selected="${i === combo.active}">
        <span class="pc-combo__code">${esc(code)}</span>
        <span class="pc-combo__name">${esc(c.name || '')}</span>
        ${row ? `<span class="pc-combo__tag">Đã có · ${esc(row.block)} · HK ${row.semester}</span>` : ''}
        <span class="pc-combo__cr">${fmt(courseCredits(c))} TC</span>
      </div>`;
    }).join('');
    list.querySelector('.is-active')?.scrollIntoView({ block: 'nearest' });
  }

  function comboOpen(query) {
    combo.items = comboMatches(query);
    combo.active = combo.items.length ? 0 : -1;
    combo.open = true;
    comboRender();
  }
  function comboClose() { if (combo.open) { combo.open = false; comboRender(); } }
  function comboPick(code) {
    const input = editor.root.querySelector('[data-pc-code]');
    const c = editor.catalog.get(code);
    input.value = c ? `${code} — ${c.name}` : code;
    comboClose();
    setError('');
  }
  const typedCode = () => (editor.root.querySelector('[data-pc-code]').value.trim().split(/\s+/)[0] || '').toUpperCase();

  function addCourse() {
    const root = editor.root;
    let code = typedCode();
    if (code && !editor.catalog.has(code) && combo.items.length === 1) code = combo.items[0].code;
    const semester = Number(root.querySelector('[data-pc-new-semester]').value);
    const block = root.querySelector('[data-pc-new-block]').value;
    const spec = block === SPEC_BLOCK && hasSpecs() ? (root.querySelector('[data-pc-new-spec]').value || null) : null;
    const kindValue = root.querySelector('[data-pc-new-kind]').value;
    if (!code) return setError('Hãy tìm và chọn một học phần.');
    const course = editor.catalog.get(code);
    if (!course) return setError(`Không tìm thấy học phần ${code} trong danh mục.`);
    if (course.archived) return setError(`Học phần ${code} đã lưu trữ.`);
    const siblings = editor.rows.filter((r) => r.code === code);
    // Một học phần chỉ xuất hiện 1 lần trong CTĐT, trừ khối II.2: có thể thuộc nhiều chuyên ngành (mỗi chuyên ngành
    // một dòng, bắt buộc ở chuyên ngành này và tự chọn ở chuyên ngành khác).
    const conflict = siblings.find((r) => !(block === SPEC_BLOCK && r.block === SPEC_BLOCK && spec && r.spec && r.spec !== spec));
    if (conflict) {
      const where = conflict.spec ? `chuyên ngành ${specName(conflict.spec)}` : `khối ${conflict.block}`;
      return setError(`Học phần ${code} đã có trong CTĐT này (${where}, học kỳ ${conflict.semester}). ` +
        'Chỉ khối II.2 mới thêm được cùng một học phần cho nhiều chuyên ngành khác nhau.');
    }
    const first = siblings[0];
    editor.rows.push({ uid: ++uidSeq, code, block, spec, kind: kindValue === 'auto' ? defaultKind(code) : kindValue,
      // Cùng một học phần giữ chung học kỳ và tiên quyết/song hành ở mọi chuyên ngành.
      semester: first ? first.semester : semester,
      prerequisite: first ? { ...first.prerequisite, codes: [...first.prerequisite.codes] } : { mode: 'catalog', codes: [] },
      corequisite: first ? { ...first.corequisite, codes: [...first.corequisite.codes] } : { mode: 'catalog', codes: [] } });
    setError('');
    root.querySelector('[data-pc-code]').value = '';
    root.querySelector('[data-pc-code]').focus();
    comboClose();
    touch();
  }

  function bind(root) {
    root.addEventListener('click', (e) => {
      if (e.target.closest('[data-pc-add]')) { e.preventDefault(); addCourse(); return; }
      const pick = e.target.closest('[data-pc-pick]');
      if (pick) { comboPick(pick.dataset.pcPick); root.querySelector('[data-pc-code]').focus(); return; }
      const ok = e.target.closest('[data-pc-confirm]');
      if (ok) { confirmSettings(Number(ok.closest('[data-pc-row]').dataset.pcRow)); return; }
      const toggle = e.target.closest('[data-pc-rel-toggle]');
      if (toggle) {
        const uid = Number(toggle.closest('[data-pc-row]').dataset.pcRow);
        if (editor.expanded.has(uid)) closeSettings(uid);
        else {
          const row = editor.rows.find((r) => r.uid === uid);
          if (row) { editor.expanded.add(uid); editor.drafts.set(uid, cloneRow(row)); }
        }
        render(); return;
      }
      const remove = e.target.closest('[data-pc-remove]');
      if (remove) {
        const uid = Number(remove.closest('[data-pc-row]').dataset.pcRow);
        closeSettings(uid);
        editor.rows = editor.rows.filter((r) => r.uid !== uid); touch();
      }
    });
    root.addEventListener('input', (e) => { if (e.target.matches('[data-pc-code]')) comboOpen(e.target.value); });
    root.addEventListener('focusin', (e) => { if (e.target.matches('[data-pc-code]') && !combo.open) comboOpen(e.target.value); });
    root.addEventListener('mousedown', (e) => { if (e.target.closest('[data-pc-pick]')) e.preventDefault(); });
    document.addEventListener('click', (e) => { if (editor.root && !e.target.closest('[data-pc-combo]')) comboClose(); });
    root.addEventListener('keydown', (e) => {
      if (e.target.matches('[data-pc-code]')) {
        if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
          e.preventDefault();
          if (!combo.open) { comboOpen(e.target.value); return; }
          const n = combo.items.length; if (!n) return;
          combo.active = (combo.active + (e.key === 'ArrowDown' ? 1 : -1) + n) % n;
          comboRender(); return;
        }
        if (e.key === 'Escape') { comboClose(); return; }
        if (e.key === 'Tab') { comboClose(); return; }
      }
      if (e.key !== 'Enter') return;
      if (e.target.matches('[data-pc-code]')) {
        e.preventDefault();
        if (combo.open && combo.active >= 0) comboPick(combo.items[combo.active].code);
        else addCourse();
      }
      else if (e.target.matches('input')) e.preventDefault();  // không submit form khi nhập X
    });
    root.addEventListener('change', (e) => {
      if (e.target.matches('[data-pc-code]')) return;
      if (e.target.matches('[data-pc-new-block]')) { render(); return; }
      if (e.target.matches('[data-pc-x]')) {
        const id = e.target.dataset.pcX;
        editor.requirements[id] = { ...(editor.requirements[id] || {}), x: e.target.value === '' ? null : Number(e.target.value) };
        touch(); return;
      }
      if (e.target.matches('[data-pc-unit]')) {
        const id = e.target.dataset.pcUnit;
        editor.requirements[id] = { ...(editor.requirements[id] || {}), unit: e.target.value };
        touch(); return;
      }
      const tr = e.target.closest('[data-pc-row]'); if (!tr) return;
      // Mọi ô chọn trong ô ⚙ chỉ sửa bản nháp; khung chỉ đổi khi bấm Xác nhận.
      const row = editor.drafts.get(Number(tr.dataset.pcRow)); if (!row) return;
      if (e.target.matches('[data-pc-semester]')) row.semester = Number(e.target.value);
      if (e.target.matches('[data-pc-kind]')) row.kind = e.target.value;
      if (e.target.matches('[data-pc-block]')) { row.block = e.target.value; if (row.block !== SPEC_BLOCK) row.spec = null; }
      if (e.target.matches('[data-pc-spec]')) row.spec = e.target.value || null;
      if (e.target.matches('[data-pc-rel-mode]')) {
        const rel = e.target.dataset.pcRelMode;
        row[rel] = { mode: e.target.value, codes: e.target.value === 'custom' ? (row[rel].codes.length ? row[rel].codes : [...catalogRelation(row, rel)]) : [] };
      }
      if (e.target.matches('[data-pc-rel-codes]')) {
        const rel = e.target.dataset.pcRelCodes;
        const codes = parseCodes(e.target.value).filter((c) => c !== row.code);
        const unknown = codes.filter((c) => editor.catalog.size && !editor.catalog.has(c));
        setError(unknown.length ? `${RELATIONS[rel].label} của ${row.code}: không tìm thấy ${unknown.join(', ')} trong danh mục.` : '');
        row[rel] = { mode: 'custom', codes };
      }
      render();
    });
  }

  /**
   * courses: [{code, semester, kind, block, specialization}]
   * sectionList: [{block, specialization, elective_required, elective_unit}]
   * options: {block_options, specialization_options, semester_limit, readonly}; readonly: chỉ hiển thị, không có form thêm/sửa
   */
  async function mount(root, courses = [], sectionList = [], options = {}) {
    editor.readonly = Boolean(options.readonly);
    if (editor.root !== root && !editor.readonly) { bind(root); }
    editor.root = root;
    if (options.block_options?.length) editor.blocks = options.block_options;
    if (options.specialization_options) editor.specs = options.specialization_options;
    editor.maxSemesters = Number(options.semester_limit) || MAX_SEMESTERS;
    const relation = (mode, codes) => ({ mode: mode || 'catalog', codes: mode === 'custom' ? [...(codes || [])] : [] });
    editor.rows = courses.map((c) => ({ uid: ++uidSeq, code: String(c.code || c.course_code).toUpperCase(), semester: Number(c.semester) || 1,
      kind: c.kind || 'required', block: c.block || 'II.2', spec: c.block === SPEC_BLOCK ? (c.specialization || null) : null,
      prerequisite: relation(c.prerequisite_mode, c.prerequisites), corequisite: relation(c.corequisite_mode, c.corequisites),
      catalogPrereqs: c.catalog_prerequisites, catalogCoreqs: c.catalog_corequisites }));
    editor.expanded = new Set();
    editor.drafts = new Map();
    editor.requirements = {};
    sectionList.forEach((s) => {
      if (s.elective_required != null) editor.requirements[sectionId(s.block, s.specialization)] = { x: Number(s.elective_required), unit: s.elective_unit };
    });
    editor.dirty = false;
    setError('');
    if (!editor.readonly) {
      const semSelect = root.querySelector('[data-pc-new-semester]');
      const blockSelect = root.querySelector('[data-pc-new-block]');
      const specSelect = root.querySelector('[data-pc-new-spec]');
      const kindSelect = root.querySelector('[data-pc-new-kind]');
      // Lần đầu: khối I.1; các lần nạp lại (sau khi lưu) giữ đúng giá trị đang chọn.
      const prior = { block: blockSelect.value, semester: semSelect.value, spec: specSelect.value, kind: kindSelect.value };
      const choice = blockSelect.options.length ? prior : { block: DEFAULT_BLOCK };
      semSelect.innerHTML = semOptions(Number(choice.semester) || 1);
      blockSelect.innerHTML = blockOptions(choice.block || DEFAULT_BLOCK);
      specSelect.innerHTML = specOptions(choice.spec || null);
      kindSelect.value = choice.kind || kindSelect.value;
      semSelect.value = String(Number(choice.semester) || 1);
    }
    render();
    try {
      const catalog = await loadCatalog();
      editor.catalog = new Map(catalog.map((c) => [String(c.code).toUpperCase(), c]));
      if (!editor.readonly) root.querySelector('[data-pc-datalist]').innerHTML = catalog.filter((c) => !c.archived)
        .map((c) => `<option value="${esc(c.code)}">${esc(c.name)} (${fmt(courseCredits(c))} TC)</option>`).join('');
      render();
    } catch (err) { setError(err.message); }
  }

  const sectionText = (id) => {
    const [a, b, ...spec] = String(id || '').split('_');
    const block = `${a}.${b}`;
    return `khối ${block} ${blockName(block)}` + (spec.length ? ` – CN ${specName(spec.join('_'))}` : '');
  };
  const ERRORS = {
    DUPLICATE_PROGRAM_COURSE: (c) => `Học phần ${c} bị lặp: mỗi học phần chỉ xuất hiện 1 lần trong một CTĐT (riêng khối II.2 được lặp ở các chuyên ngành khác nhau).`,
    SPECIALIZATION_SEMESTER_MISMATCH: (c) => `Học phần ${c} thuộc nhiều chuyên ngành phải cùng một học kỳ khuyến nghị.`,
    SPECIALIZATION_RELATION_MISMATCH: (c) => `Học phần ${c} thuộc nhiều chuyên ngành phải có cùng tiên quyết/song hành.`,
    INVALID_SEMESTER: (c) => `Học kỳ của học phần ${c} không hợp lệ (1–${editor.maxSemesters}, theo thời gian đào tạo của CTĐT).`,
    INVALID_BLOCK: (c) => `Học phần ${c} chưa được xếp vào khối kiến thức hợp lệ.`,
    SPECIALIZATION_ONLY_IN_II2: (c) => `${c}: chỉ khối II.2 Ngành mới có phần riêng theo chuyên ngành.`,
    SPECIALIZATION_NOT_FOUND: (c) => `Không tìm thấy chuyên ngành ${c} trong ontology.`,
    SPECIALIZATION_NOT_IN_PROGRAM: (c) => `Chuyên ngành ${specName(c)} chưa được chọn cho CTĐT này. Hãy thêm chuyên ngành trong mục "Thông tin chung" hoặc chuyển học phần về phần chung của ngành.`,
    INVALID_COURSE_KIND: (c) => `Loại (bắt buộc/tự chọn) của học phần ${c} không hợp lệ.`,
    COURSE_ARCHIVED: (c) => `Học phần ${c} đã lưu trữ, không thể đưa vào CTĐT.`,
    COURSE_NOT_FOUND_OR_AMBIGUOUS: (c) => `Không tìm thấy học phần ${c} trong ontology.`,
    ELECTIVE_REQUIREMENT_MISSING: (s) => `Hãy nhập X (số phải tích lũy) cho phần tự chọn của ${sectionText(s)}.`,
    ELECTIVE_REQUIREMENT_WITHOUT_COURSES: (s) => `${sectionText(s)} có X nhưng chưa có học phần tự chọn nào.`,
    ELECTIVE_REQUIREMENT_EXCEEDS_OPTIONS: (s) => `${sectionText(s)}: X lớn hơn tổng các học phần tự chọn được đưa ra.`,
    INVALID_ELECTIVE_REQUIREMENT: (s) => `${sectionText(s)}: X không hợp lệ (lớn hơn 0; số học phần phải là số nguyên, tín chỉ là bội số 0,5).`,
    INVALID_ELECTIVE_UNIT: (s) => `${sectionText(s)}: đơn vị X không hợp lệ.`,
    DUPLICATE_SECTION: (s) => `${sectionText(s)} bị khai báo trùng.`,
    PREREQUISITE_NOT_FOUND: (v) => { const [c, p] = v.split(','); return `Tiên quyết của ${c}: không tìm thấy học phần ${p} trong danh mục.`; },
    PREREQUISITE_ARCHIVED: (v) => { const [c, p] = v.split(','); return `Tiên quyết của ${c}: học phần ${p} đã lưu trữ.`; },
    PREREQUISITE_SELF: (c) => `${c} không thể là tiên quyết của chính nó.`,
    PREREQUISITE_CYCLE: (c) => `Tiên quyết riêng của ${c} tạo thành vòng lặp (… cần ${c} và ${c} lại cần …).`,
    INVALID_PREREQUISITE_MODE: (c) => `Cách xác định tiên quyết của ${c} không hợp lệ.`,
    INVALID_PREREQUISITES: (c) => `Danh sách tiên quyết của ${c} không hợp lệ.`,
    COREQUISITE_NOT_FOUND: (v) => { const [c, p] = v.split(','); return `Song hành của ${c}: không tìm thấy học phần ${p} trong danh mục.`; },
    COREQUISITE_ARCHIVED: (v) => { const [c, p] = v.split(','); return `Song hành của ${c}: học phần ${p} đã lưu trữ.`; },
    COREQUISITE_SELF: (c) => `${c} không thể song hành với chính nó.`,
    INVALID_COREQUISITE_MODE: (c) => `Cách xác định song hành của ${c} không hợp lệ.`,
    INVALID_COREQUISITES: (c) => `Danh sách song hành của ${c} không hợp lệ.`,
    PREREQUISITE_COREQUISITE_CONFLICT: (v) => { const [c, p] = v.split(','); return `${p} không thể vừa là tiên quyết vừa là song hành của ${c}.`; },
    PROGRAM_ARCHIVED: () => 'CTĐT đã lưu trữ, hãy khôi phục trước khi sửa khung.',
    PROGRAM_ALREADY_EXISTS: () => 'Mã CTĐT đã tồn tại.',
    INVALID_PROGRAM: () => 'Mã hoặc tên CTĐT không hợp lệ.',
    INVALID_PROGRAM_COURSES: () => 'Danh sách học phần không hợp lệ.',
    INVALID_SECTIONS: () => 'Thông tin khối kiến thức không hợp lệ.',
  };
  function explain(text) {
    const [code, ...rest] = String(text || '').split(':');
    return ERRORS[code] ? ERRORS[code](rest.join(':')) : text;
  }

  /** Chuyên ngành của CTĐT thay đổi trong form thông tin chung (chưa lưu): cập nhật ngay lựa chọn khối II.2. */
  function setSpecializations(specs) {
    editor.specs = (specs || []).map((s) => ({ id: s.id, name: s.name }));
    const root = editor.root; if (!root) return;
    const select = root.querySelector('[data-pc-new-spec]');
    const keep = select.value;
    select.innerHTML = specOptions(editor.specs.some((s) => s.id === keep) ? keep : null);
    render();
  }

  window.ProgramCourseEditor = {
    mount,
    setSpecializations,
    explain,
    isDirty: () => editor.dirty,
    collect: () => editor.rows.map((r) => ({ course_code: r.code, semester: r.semester, kind: r.kind, block: r.block, specialization: r.spec,
      prerequisite_mode: r.prerequisite.mode, prerequisites: r.prerequisite.codes,
      corequisite_mode: r.corequisite.mode, corequisites: r.corequisite.codes })),
    collectSections: () => sections().filter((s) => s.elective.length)
      .map((s) => ({ block: s.block, specialization: s.spec, elective_required: s.x ?? null, elective_unit: s.unit })),
  };
})();
