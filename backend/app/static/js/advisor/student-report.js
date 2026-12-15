/** Báo cáo tư vấn một sinh viên: đánh giá tiến độ và lịch sử tư vấn (phần nhóm học phần do progress-groups.js vẽ). */
(() => {
  'use strict';
  const root = document.getElementById('studentReport');
  if (!root) return;
  const id = encodeURIComponent(root.dataset.studentId);
  const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const LABEL = { ON_TRACK: 'Đúng tiến độ', AT_RISK: 'Có nguy cơ chậm tiến độ', BEHIND_SCHEDULE: 'Chậm tiến độ', UNKNOWN: 'Chưa xác định' };
  const json = (url) => fetch(url).then((r) => r.json());

  json(`/api/advisor/risk-analysis/${id}`).then((p) => {
    const d = p.data || {};
    document.getElementById('rpRisk').innerHTML = p.success
      ? `<p><b>${esc(LABEL[d.progress_status] || d.progress_status)}</b>. ${esc(d.message || '')}</p>`
      : '<p>Không có dữ liệu đánh giá.</p>';
  }).catch(() => { document.getElementById('rpRisk').textContent = 'Không tải được đánh giá.'; });

  json(`/api/advisor/consultations/${id}`).then((p) => {
    const rows = p.data || [];
    document.getElementById('rpConsults').innerHTML = rows.length
      ? `<table><thead><tr><th>Ngày</th><th>Cố vấn</th><th>Kế hoạch đã xác nhận</th><th>Nhận xét</th></tr></thead><tbody>${rows.map((r) => `<tr>
          <td>${esc(String(r.created_at || '').replace('T', ' '))}</td><td>${esc(r.advisor_name)}</td>
          <td>${(r.recommended_courses || []).map((c) => esc(c.code || c.course_code)).join(', ')} (${esc(r.total_credits)} TC)</td>
          <td class="rp-note">${esc(r.notes || '—')}</td></tr>`).join('')}</tbody></table>`
      : '<p>Chưa có lần tư vấn nào được ghi nhận.</p>';
  }).catch(() => { document.getElementById('rpConsults').textContent = 'Không tải được lịch sử tư vấn.'; });
})();
