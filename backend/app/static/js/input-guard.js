/**
 * Bảo vệ mọi ô nhập trên toàn hệ thống: chuẩn hóa UTF-8 (NFC), bỏ ký tự điều khiển và chặn mã SQL.
 * - Không đụng vào ô mật khẩu hoặc ô có data-allow-raw.
 * - Không ghi đè value khi bộ gõ tiếng Việt (Telex/VNI) đang ghép dấu; lọc lại ở compositionend.
 * Máy chủ vẫn kiểm tra lại (services/input_guard.py), nên đây chỉ là lớp phản hồi sớm cho người dùng.
 */
(() => {
  const CONTROL = new RegExp('[\\u0000-\\u0008\\u000B\\u000C\\u000E-\\u001F\\u007F\\uFFFD\\u200B-\\u200F\\u2028\\u2029\\uFEFF]', 'g');
  const SQL = [
    /\bunion\b\s+(?:all\s+)?\bselect\b/i,
    /\b(?:select|delete)\b[^\n]{0,80}\bfrom\b/i,
    /\binsert\s+into\b/i,
    /\bupdate\b[^\n]{0,60}\bset\b/i,
    /\b(?:drop|alter|truncate|create)\s+(?:table|database|schema|view|index|user)\b/i,
    /\b(?:exec|execute)\b\s*(?:\(|xp_|sp_)/i,
    /;\s*(?:select|insert|update|delete|drop|alter|truncate|exec|execute|create|shutdown)\b/i,
    /['"]\s*(?:or|and)\s+[\w'"]+\s*(?:=|like)\s*[\w'"]+/i,
    /\b(?:or|and)\b\s+\d+\s*=\s*\d+/i,
    /['"]\s*;/,
    /\/\*[\s\S]*?\*\//,
    /--\s*$/,
    /['"]\s*--/,
    /\b(?:sleep|benchmark|pg_sleep)\s*\(/i,
    /\bwaitfor\s+delay\b/i,
    /\binformation_schema\b|\bxp_cmdshell\b|\bsqlite_master\b/i,
  ];
  const looksLikeSql = (text) => SQL.some((re) => re.test(text));
  const normalize = (text) => text.normalize('NFC').replace(CONTROL, '');

  const TEXT_TYPES = new Set(['text', 'search', 'email', 'tel', 'url', '']);
  const isGuarded = (el) => el && (
    (el.tagName === 'TEXTAREA') || (el.tagName === 'INPUT' && TEXT_TYPES.has((el.getAttribute('type') || '').toLowerCase()))
  ) && !('allowRaw' in el.dataset) && !/pass|pwd|secret|token/i.test(el.name || el.id || '');

  const lastSafe = new WeakMap();
  let lastNotice = 0;
  const notify = () => {
    if (Date.now() - lastNotice < 3000) return;
    lastNotice = Date.now();
    const msg = 'Nội dung nhập giống mã SQL nên đã bị loại bỏ.';
    if (window.UIComponents?.showAlert) window.UIComponents.showAlert(msg, { type: 'warning' });
  };

  function guard(el) {
    const raw = el.value;
    let value = normalize(raw);
    if (looksLikeSql(value)) {
      value = lastSafe.get(el) ?? '';
      notify();
    }
    lastSafe.set(el, value);
    if (value === raw) return;
    const caret = Math.max(0, Math.min(value.length, (el.selectionStart ?? value.length) - (raw.length - value.length)));
    el.value = value;
    try { el.setSelectionRange(caret, caret); } catch { /* một số kiểu input không hỗ trợ */ }
  }

  // Khi đang gõ chỉ thu hồi nội dung giống SQL; không ghi đè value nếu không cần
  // (bộ gõ tiếng Việt sửa chữ vừa gõ bằng xóa-rồi-chèn, ghi đè giữa chừng làm mất chữ).
  // Chuẩn hóa NFC/ký tự điều khiển chỉ chạy khi rời ô, khi đổi giá trị hoặc khi gửi form.
  document.addEventListener('input', (e) => {
    if (e.isComposing || !isGuarded(e.target)) return;
    if (looksLikeSql(normalize(e.target.value))) guard(e.target);
    else lastSafe.set(e.target, e.target.value);
  }, true);
  document.addEventListener('change', (e) => { if (isGuarded(e.target)) guard(e.target); }, true);
  document.addEventListener('focusout', (e) => { if (isGuarded(e.target)) guard(e.target); }, true);
  document.addEventListener('submit', (e) => {
    e.target.querySelectorAll?.('input, textarea').forEach((el) => { if (isGuarded(el)) guard(el); });
  }, true);
})();
