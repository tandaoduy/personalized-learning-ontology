/* Hộp thoại xác nhận/thông báo/biểu mẫu, dựa trên component modal-dialog dùng chung. */
(function () {
    function release(backdrop) {
        backdrop.remove();
        if (!document.querySelector('.ui-modal-backdrop')) document.body.style.overflow = '';
    }

    function node(content) {
        if (content instanceof Node) return content;
        const p = document.createElement('p');
        p.style.margin = '0';
        p.textContent = String(content ?? '');
        return p;
    }

    /** Mở modal component. actions: [{label, variant, onClick(ctx), close:false để giữ modal mở}] */
    function open({ title = '', description = '', body = '', actions = [], size = 'md' } = {}) {
        const ctx = {};
        const wrapped = actions.map((action) => ({
            ...action,
            close: false,
            onClick: () => {
                // Đang xử lý (vd. đang ghi ontology): bỏ qua cú bấm lặp, tránh gửi yêu cầu hai lần.
                if (ctx.busy) return;
                const result = action.onClick ? action.onClick(ctx) : undefined;
                const pending = result && typeof result.then === 'function';
                const buttons = pending && ctx.el ? Array.from(ctx.el.querySelectorAll('.ui-modal__footer button')) : [];
                if (pending) { ctx.busy = true; buttons.forEach((b) => { b.disabled = true; }); ctx.el?.setAttribute('aria-busy', 'true'); }
                Promise.resolve(result).then((keep) => { if (action.close !== false && keep !== false) ctx.close(); })
                    .finally(() => {
                        if (!pending) return;
                        ctx.busy = false; buttons.forEach((b) => { b.disabled = false; }); ctx.el?.removeAttribute('aria-busy');
                    });
            },
        }));
        const backdrop = window.UIComponents.showModalDialog({ title, description, content: node(body), actions: wrapped, size });
        ctx.el = backdrop;
        ctx.close = () => release(backdrop);
        // Đóng bằng nút X hoặc nhấn ra ngoài cũng phải dọn khóa cuộn trang.
        const watcher = new MutationObserver(() => {
            if (!document.body.contains(backdrop)) { watcher.disconnect(); ctx.onDismiss?.(); release(backdrop); }
        });
        watcher.observe(document.body, { childList: true });
        document.addEventListener('keydown', function onKey(event) {
            if (!document.body.contains(backdrop)) { document.removeEventListener('keydown', onKey); return; }
            const top = Array.from(document.querySelectorAll('.ui-modal-backdrop')).pop();
            if (event.key === 'Escape' && top === backdrop) { ctx.close(); }
        });
        return ctx;
    }

    function confirm({ title = 'Xác nhận', message = '', confirmLabel = 'Xác nhận', cancelLabel = 'Hủy', danger = false } = {}) {
        return new Promise((resolve) => {
            let settled = false;
            const done = (value) => { if (!settled) { settled = true; resolve(value); } };
            const ctx = open({
                title, body: message, size: 'sm',
                actions: [
                    { label: cancelLabel, variant: 'outline', onClick: () => done(false) },
                    { label: confirmLabel, variant: danger ? 'danger' : 'primary', onClick: () => done(true) },
                ],
            });
            ctx.onDismiss = () => done(false);
        });
    }

    /**
     * Thông báo dạng alert (toast) sát góc phải màn hình, thay cho hộp thoại có nút "Đã hiểu".
     * Trả về Promise để mã gọi cũ (`await UIDialogs.alert(...)`) vẫn chạy; promise xong sau một nhịp ngắn
     * để các trang tải lại ngay sau khi báo không làm mất thông báo quá nhanh.
     * Thông báo chứa mật khẩu mặc định (cần đọc/chép) vẫn dùng hộp thoại: truyền { modal: true } hoặc tự nhận diện.
     */
    function alertDialog(message, title = 'Thông báo', options = {}) {
        const text = String(message ?? '');
        const needsModal = options.modal || /mật khẩu/i.test(text);
        if (needsModal || !window.UIComponents?.showAlert) {
            return new Promise((resolve) => {
                const ctx = open({ title, body: message, size: 'sm', actions: [{ label: 'Đã hiểu', onClick: () => resolve() }] });
                ctx.onDismiss = resolve;
            });
        }
        const isError = /thất bại|không (?:thực hiện|xoá|xóa|thể|thành công)|lỗi/i.test(`${title} ${text}`);
        const isWarn = !isError && /^(?:cảnh báo|lưu ý)/i.test(title);
        const type = isError ? 'error' : isWarn ? 'warning' : (/thành công|đã (?:lưu|tạo|thêm|xoá|xóa|cập nhật)/i.test(`${title} ${text}`) ? 'success' : 'info');
        const duration = options.duration ?? Math.min(15000, Math.max(4500, text.length * 70));
        window.UIComponents.showAlert(title && title !== 'Thông báo' ? `${title}: ${text}` : text, { type, duration });
        return new Promise((resolve) => setTimeout(resolve, 1200));
    }

    /** Lỗi hiển thị ngay dưới ô nhập (ô nằm trong .toh-field, có thuộc tính name). */
    function setFieldError(root, name, message) {
        const label = root.querySelector(`[name="${name}"]`)?.closest('.toh-field');
        if (!label) return;
        let note = label.querySelector('.toh-field__err');
        if (!note) { note = document.createElement('p'); note.className = 'toh-field__err'; note.setAttribute('role', 'alert'); label.appendChild(note); }
        note.textContent = message || '';
        label.classList.toggle('has-error', Boolean(message));
    }
    function clearFieldErrors(root) {
        root.querySelectorAll('.toh-field [name]').forEach((input) => setFieldError(root, input.name, ''));
        const general = root.querySelector('[data-err]'); if (general) general.textContent = '';
    }
    function autoClearErrors(root) {
        const clear = (event) => { if (event.target.name) setFieldError(root, event.target.name, ''); };
        root.addEventListener('input', clear); root.addEventListener('change', clear);
    }

    window.UIDialogs = { open, confirm, alert: alertDialog, setFieldError, clearFieldErrors, autoClearErrors };
})();
