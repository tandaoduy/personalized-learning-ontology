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
                const result = action.onClick ? action.onClick(ctx) : undefined;
                Promise.resolve(result).then((keep) => { if (action.close !== false && keep !== false) ctx.close(); });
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

    function alertDialog(message, title = 'Thông báo') {
        return new Promise((resolve) => {
            const ctx = open({ title, body: message, size: 'sm', actions: [{ label: 'Đã hiểu', onClick: () => resolve() }] });
            ctx.onDismiss = resolve;
        });
    }

    window.UIDialogs = { open, confirm, alert: alertDialog };
})();
