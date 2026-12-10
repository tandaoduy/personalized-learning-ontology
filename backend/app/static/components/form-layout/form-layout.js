(function () {
    function createField({ label = "", type = "text", name = "", placeholder = "", value = "", options = [] } = {}) {
        const field = document.createElement("div");
        field.className = "ui-field";
        field.dataset.fieldName = name;

        const labelEl = document.createElement("label");
        labelEl.textContent = label;

        const input = document.createElement(type === "textarea" ? "textarea" : type === "select" ? "select" : "input");
        if (type !== "textarea" && type !== "select") {
            input.type = type;
        }
        if (type === "select") {
            options.forEach((option) => {
                const optionEl = document.createElement("option");
                optionEl.value = option.value || "";
                optionEl.textContent = option.label || option.value || "";
                input.appendChild(optionEl);
            });
        }
        input.name = name;
        input.placeholder = placeholder;
        input.value = value;

        const error = document.createElement("p");
        error.className = "ui-field__error";
        error.hidden = true;

        if (type === "password") {
            const wrap = document.createElement("div");
            wrap.className = "ui-field__password";
            const toggle = document.createElement("button");
            toggle.type = "button";
            toggle.className = "ui-field__eye";
            toggle.setAttribute("aria-label", "Hiện mật khẩu");
            toggle.setAttribute("aria-pressed", "false");
            const eyeOpen = '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>';
            const eyeOff = '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17.94 17.94A10.9 10.9 0 0 1 12 19c-6.5 0-10-7-10-7a18.5 18.5 0 0 1 5.06-5.94M9.9 4.24A10.9 10.9 0 0 1 12 5c6.5 0 10 7 10 7a18.5 18.5 0 0 1-2.16 3.19M14.12 14.12a3 3 0 1 1-4.24-4.24"/><path d="M1 1l22 22"/></svg>';
            toggle.innerHTML = eyeOpen;
            toggle.addEventListener("click", () => {
                const show = input.type === "password";
                input.type = show ? "text" : "password";
                toggle.innerHTML = show ? eyeOff : eyeOpen;
                toggle.setAttribute("aria-label", show ? "Ẩn mật khẩu" : "Hiện mật khẩu");
                toggle.setAttribute("aria-pressed", String(show));
            });
            wrap.append(input, toggle);
            field.append(labelEl, wrap, error);
            return field;
        }

        field.append(labelEl, input, error);
        return field;
    }

    function createFormLayout({ twoColumns = false, children = [] } = {}) {
        const form = document.createElement("form");
        form.className = `ui-form${twoColumns ? " ui-form--two-columns" : ""}`;
        children.forEach((child) => form.appendChild(child));
        return form;
    }

    window.UIComponents = window.UIComponents || {};
    window.UIComponents.createField = createField;
    window.UIComponents.createFormLayout = createFormLayout;
})();
