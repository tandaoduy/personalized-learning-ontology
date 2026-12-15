/** Hộp thoại xem trước thay đổi khung CTĐT: liệt kê học phần thêm/bỏ/đổi và số sinh viên bị ảnh hưởng trước khi lưu. */
(() => {
  'use strict';
  const el = (tag, text, cls) => { const n = document.createElement(tag); if (text != null) n.textContent = text; if (cls) n.className = cls; return n; };

  function group(title, rows, describe, tone) {
    if (!rows.length) return null;
    const box = el('div'); box.style.margin = '12px 0 0';
    const head = el('strong', `${title} (${rows.length})`); head.style.color = tone; box.append(head);
    const list = el('ul'); list.style.cssText = 'margin:6px 0 0;padding-left:20px;max-height:140px;overflow:auto;font-size:.9rem';
    rows.forEach((row) => list.append(el('li', `${row.code} · ${row.name || ''}${describe(row)}`)));
    box.append(list);
    return box;
  }

  function render(preview) {
    const root = el('div');
    const summary = el('p', `Số học phần: ${preview.course_count.before} → ${preview.course_count.after}. ` +
      `Tổng tín chỉ sau khi lưu: ${preview.credits_after}.`);
    summary.style.margin = '0';
    root.append(summary);
    if (!preview.has_changes) root.append(el('p', 'Không có thay đổi về danh sách học phần (có thể chỉ đổi cấu trúc nhóm tự chọn).'));
    [group('Thêm', preview.added, (r) => ` (HK${r.semester}, ${r.kind === 'elective' ? 'tự chọn' : 'bắt buộc'})`, '#15803d'),
     group('Bỏ khỏi CTĐT', preview.removed, (r) => ` (đang ở HK${r.semester})`, '#b91c1c'),
     group('Thay đổi', preview.changed, (r) => ` — ${r.changes.join('; ')}`, '#b45309')]
      .filter(Boolean).forEach((n) => root.append(n));

    const impact = el('div'); impact.style.cssText = 'margin-top:16px;padding:12px;border-radius:8px;background:#fffbeb;border:1px solid #fde68a';
    if (preview.affected_students) {
      impact.append(el('strong', `Ảnh hưởng: ${preview.affected_students} sinh viên thuộc ${preview.affected_classes.length} lớp đang theo CTĐT này`));
      impact.append(el('p', preview.affected_classes.map((c) => `${c.academic_class} (${c.student_count})`).join(', ')));
      impact.append(el('p', 'Các kế hoạch học tập đã sinh trước đó cho những sinh viên này cần được sinh lại để khớp khung mới.'));
    } else {
      impact.append(el('strong', 'Chưa có lớp hoặc sinh viên nào đang theo CTĐT này.'));
    }
    impact.lastChild.style.margin = '6px 0 0';
    root.append(impact);
    const note = el('p', 'Bản ontology hiện tại sẽ được sao lưu tự động; có thể khôi phục tại mục "Phiên bản ontology".');
    note.style.cssText = 'margin:12px 0 0;font-size:.85rem;color:#64748b';
    root.append(note);
    return root;
  }

  window.ChangePreview = {
    confirm: (preview) => window.UIDialogs.confirm({
      title: 'Xem trước thay đổi trước khi lưu', message: render(preview), confirmLabel: 'Xác nhận và lưu',
    }),
  };
})();
