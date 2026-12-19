function escapeHtml(unsafe) {
    if (!unsafe) return "";
    return unsafe
         .toString()
         .replace(/&/g, "&amp;")
         .replace(/</g, "&lt;")
         .replace(/>/g, "&gt;")
         .replace(/"/g, "&quot;")
         .replace(/'/g, "&#039;");
}

document.addEventListener("DOMContentLoaded", () => {
    const container = document.getElementById("planPageContainer");
    const studentId = container.dataset.studentId;
    // Cố vấn dùng chung trang này để sinh kế hoạch cho sinh viên; bước xác nhận chuyển sang trang chốt kế hoạch.
    const isAdvisor = container.dataset.viewer === "advisor";
    document.body.dataset.activeRole = isAdvisor ? "advisor" : "student-plan";
    const actor = isAdvisor
        ? { actorPseudonym: document.body.dataset.cacheUser || "advisor", actorRole: "advisor" }
        : { actorPseudonym: studentId, actorRole: "student" };

    // UI Elements
    const btnGeneratePlan = document.getElementById("btnGeneratePlan");
    const btnWelcomeGenerate = document.querySelector("[data-trigger-generate]");
    const btnGenerateAlternative = document.getElementById("btnGenerateAlternative");
    const btnConfirmPlan = document.getElementById("btnConfirmPlan");
    const btnPrintPlan = document.getElementById("btnPrintPlan");
    const btnRetryPlan = document.getElementById("btnRetryPlan");
    const stateInitial = document.getElementById("planInitialState");
    const stateLoading = document.getElementById("planLoadingState");
    const stateError = document.getElementById("planErrorState");
    const errorMessage = document.getElementById("planErrorMessage");
    const planResultContainer = document.getElementById("planResultContainer");
    
    let currentPlanData = null;
    let currentPlans = [];
    let currentSelectedPlanIndex = 0;
    let agentResult = null;
    const useAgentPlanning = window.USE_AGENT_PLANNING !== false && Boolean(window.AgentPlanning && window.AgentPlanPresenter);

    const goalInput = document.getElementById("agentGoal");
    const creditsInput = document.getElementById("agentTargetCredits");
    const statusPill = document.getElementById("agentStatusPill");
    const pipeline = document.getElementById("agentPipeline");
    const pipelineMeta = document.getElementById("agentPipelineMeta");
    const CREDIT_MIN = Number(creditsInput?.min || 10);
    const CREDIT_MAX = Number(creditsInput?.max || 27);

    const RULE_LABELS = {
        course_existence: "Tồn tại trong CTĐT",
        catalog_credit_match: "Khớp tín chỉ",
        duplicate_course: "Không trùng học phần",
        completed_course_retake: "Không học lại học phần đã đạt",
        credit_limit: "Giới hạn tín chỉ",
        prerequisite: "Tiên quyết",
        corequisite: "Song hành",
        curriculum_membership: "Thuộc chương trình",
        prior_study: "Học trước",
        semester_offering: "Kỳ mở học phần",
        elective_quota: "Hạn mức tự chọn",
    };

    // ---------- Controls: goal segment + credit stepper ----------
    if (!useAgentPlanning) {
        // Legacy engine ignores goal/credits; keep the button for "another option".
        document.querySelectorAll(".agent-field").forEach(el => el.classList.add("hidden"));
        pipeline?.classList.add("hidden");
        setLabel(btnGenerateAlternative, "Tạo phương án khác");
    }

    document.querySelectorAll(".agent-segment__btn").forEach(btn => {
        btn.addEventListener("click", () => {
            document.querySelectorAll(".agent-segment__btn").forEach(b => {
                const active = b === btn;
                b.classList.toggle("is-active", active);
                b.setAttribute("aria-checked", String(active));
            });
            goalInput.value = btn.dataset.goal;
            // Follow the goal's suggested load until the student sets one by hand.
            if (!creditsTouched) {
                const suggested = goalDefaultCredits(goalInput.value);
                if (suggested) creditsInput.value = suggested;
            }
            refreshCreditHint();
            refreshDirtyState();
        });
    });

    let creditsTouched = false;
    const creditHint = document.getElementById("agentCreditHint");
    const dueCredits = Number(creditsInput?.dataset.dueCredits || 0);
    const dueCount = Number(creditsInput?.dataset.dueCount || 0);

    function goalDefaultCredits(goal) {
        const v = Number(goal === "accelerated" ? creditsInput?.dataset.defaultAccelerated : creditsInput?.dataset.defaultOnTime);
        return Number.isFinite(v) && v > 0 ? clampCredits(v) : null;
    }

    // Tell the student how the target compares with the courses due next term.
    function refreshCreditHint() {
        if (!creditHint) return;
        const limit = `Giới hạn đăng ký: ${CREDIT_MIN}–${CREDIT_MAX} TC`;
        const value = clampCredits(creditsInput?.value);
        creditHint.classList.remove("is-warning");
        if (!dueCount) { creditHint.textContent = limit; return; }
        if (value < dueCredits) {
            creditHint.classList.add("is-warning");
            creditHint.textContent = `Thấp hơn ${dueCredits} TC của ${dueCount} học phần bắt buộc đến hạn, Agent sẽ phải bỏ bớt học phần.`;
        } else if (dueCredits > CREDIT_MAX) {
            creditHint.classList.add("is-warning");
            creditHint.textContent = `${dueCount} học phần bắt buộc đến hạn cần ${dueCredits} TC, vượt mức tối đa ${CREDIT_MAX} TC.`;
        } else {
            creditHint.textContent = `Đủ cho ${dueCount} học phần bắt buộc đến hạn (${dueCredits} TC) · tối đa ${CREDIT_MAX} TC`;
        }
    }

    function clampCredits(value) {
        const n = Math.round(Number(value));
        if (!Number.isFinite(n)) return 15;
        return Math.min(CREDIT_MAX, Math.max(CREDIT_MIN, n));
    }

    document.querySelectorAll(".agent-stepper__btn").forEach(btn => {
        btn.addEventListener("click", () => {
            creditsInput.value = clampCredits(Number(creditsInput.value) + Number(btn.dataset.step));
            creditsTouched = true;
            refreshCreditHint();
            refreshDirtyState();
        });
    });
    creditsInput?.addEventListener("change", () => {
        creditsInput.value = clampCredits(creditsInput.value);
        creditsTouched = true;
        refreshCreditHint();
        refreshDirtyState();
    });
    creditsInput?.addEventListener("input", () => { creditsTouched = true; refreshCreditHint(); refreshDirtyState(); });
    refreshCreditHint();

    function readControls() {
        return { goal: goalInput?.value || "on_time", credits: clampCredits(creditsInput?.value) };
    }

    function isDirty() {
        if (!agentResult?.request) return false;
        const { goal, credits } = readControls();
        return agentResult.request.goal !== goal || Number(agentResult.request.target_credits) !== credits;
    }

    function refreshDirtyState() {
        if (!useAgentPlanning || !agentResult) return;
        const dirty = isDirty() && agentResult.status === "awaiting_feedback";
        btnGenerateAlternative.disabled = !dirty;
        btnGenerateAlternative.classList.toggle("is-attention", dirty);
    }

    function setLabel(button, text) {
        const label = button?.querySelector("[data-label]");
        if (label) label.textContent = text;
    }

    function setStatus(kind, text) {
        if (!statusPill) return;
        statusPill.className = `agent-pill agent-pill--${kind}`;
        statusPill.textContent = text;
        statusPill.style.display = text ? '' : 'none';   // không có nội dung thì ẩn hẳn nhãn
        container.classList.toggle("is-agent-running", kind === "running");
    }

    function setPipeline(mode, trace = [], elapsed = null, warnTool = null) {
        if (!pipeline) return;
        const outcomes = new Map((trace || []).map(t => [t.tool_name || t.action, t.outcome]));
        pipeline.classList.toggle("is-running", mode === "running");
        pipeline.querySelectorAll("li[data-tool]").forEach(li => {
            const outcome = outcomes.get(li.dataset.tool);
            li.classList.toggle("is-done", mode === "done" && outcome === "ok");
            li.classList.toggle("is-failed", Boolean(mode === "done" && outcome && outcome !== "ok"));
            li.classList.toggle("is-skipped", mode === "done" && !outcome);
            li.classList.toggle("is-warn", mode === "done" && li.dataset.tool === warnTool);
        });
        if (pipelineMeta) {
            pipelineMeta.textContent = mode === "running" ? "Đang chạy…"
                : (mode === "done" && elapsed != null ? `${Number(elapsed).toFixed(2)} giây` : "");
        }
    }

    function showState(state) {
        if (state === "loading") {
            setStatus("running", "Agent đang xử lý");
            setPipeline("running");
            btnGeneratePlan.disabled = true;
            btnGenerateAlternative.disabled = true;
        } else {
            btnGeneratePlan.disabled = false;
        }

        if (state === "loading" && currentPlans.length > 0) {
            const overlay = document.getElementById("planOverlayLoader");
            if (overlay) overlay.style.display = "flex";
            if (btnConfirmPlan) btnConfirmPlan.disabled = true;
            return; // keep result visible
        }

        const overlay = document.getElementById("planOverlayLoader");
        if (overlay) overlay.style.display = "none";

        stateInitial.classList.add("hidden");
        stateLoading.classList.add("hidden");
        stateError.classList.add("hidden");
        planResultContainer.classList.add("hidden");
        btnPrintPlan.disabled = true;
        btnGenerateAlternative.disabled = true;
        if (btnConfirmPlan) btnConfirmPlan.disabled = true;
        btnGenerateAlternative.classList.remove("is-attention");

        if (state === "initial") stateInitial.classList.remove("hidden");
        if (state === "loading") stateLoading.classList.remove("hidden");
        if (state === "error") {
            stateError.classList.remove("hidden");
            currentPlans = [];
            setStatus("error", "Có lỗi");
            setPipeline("idle");
        }
        if (state === "result") {
            planResultContainer.classList.remove("hidden");
            btnPrintPlan.disabled = false;
            btnGenerateAlternative.classList.remove("hidden");
            setLabel(btnGeneratePlan, "Sinh lại từ đầu");
            if (useAgentPlanning) {
                refreshDirtyState();
            } else {
                btnGenerateAlternative.disabled = false;
                setStatus("ready", "Đã có kế hoạch");
                setPipeline("idle");
            }
            if (btnConfirmPlan) btnConfirmPlan.disabled = !agentResult || agentResult.status !== 'awaiting_feedback';
        }
    }

    // ---------- Plan options + decision bar ----------
    function validationSummary(plan) {
        const checks = plan?.validation?.rule_checks || [];
        const byRule = new Map();
        checks.forEach(c => {
            const prev = byRule.get(c.rule_id);
            if (!prev || c.status !== "pass") byRule.set(c.rule_id, c.status);
        });
        const rules = plan?.validation?.checked_rules || [...byRule.keys()];
        const passed = rules.filter(r => (byRule.get(r) || "pass") === "pass").length;
        return { rules, byRule, passed, total: rules.length, status: plan?.validation?.status };
    }

    function renderPlanOptions() {
        const grid = document.getElementById("planOptionsGrid");
        const section = document.getElementById("planOptionsSection");
        if (!grid || !section) return;
        if (currentPlans.length < 2 || agentResult?.status === "confirmed") {
            section.classList.add("hidden");
            return;
        }
        // Plans with the same credit load and course count differ only by
        // swapping a few courses; those swaps already appear under "Có thể thay"
        // in the course table, so a plan chooser would add nothing.
        const credits = p => Number(p.total_recommended_credits) || 0;
        const count = p => (p.recommended_courses || []).length;
        const swapOnly = currentPlans.every(p => credits(p) === credits(currentPlans[0]) && count(p) === count(currentPlans[0]));
        if (swapOnly) {
            section.classList.add("hidden");
            return;
        }
        section.classList.remove("hidden");
        // What every plan shares vs. what makes each one different.
        const codeSets = currentPlans.map(p => new Set((p.recommended_courses || []).map(c => c.code)));
        const common = [...codeSets[0]].filter(code => codeSets.every(set => set.has(code)));
        const commonSet = new Set(common);
        const hint = document.getElementById("planOptionsHint");
        if (hint) {
            hint.textContent = common.length
                ? `${currentPlans.length} phương án đã qua kiểm định, có chung ${common.length} học phần và chỉ khác nhau ở các học phần bên dưới.`
                : `${currentPlans.length} phương án đã qua kiểm định. Nhấn vào thẻ để xem chi tiết.`;
        }
        grid.innerHTML = currentPlans.map((plan, i) => {
            const v = validationSummary(plan);
            const own = (plan.recommended_courses || []).filter(c => !commonSet.has(c.code));
            const ownCredits = own.reduce((sum, c) => sum + (Number(c.credits) || 0), 0);
            const diffHtml = own.length ? `
                    <span class="plan-option__diff">
                        <span class="plan-option__diff-title">Học phần riêng của phương án · ${own.length} học phần, ${ownCredits} TC</span>
                        ${own.map(c => `<span class="plan-option__diff-item"><b>${escapeHtml(c.code)}</b> ${escapeHtml(c.name || "")}<em>${c.credits} TC</em></span>`).join("")}
                    </span>` : `<span class="plan-option__diff plan-option__diff--same">Giống hệt các phương án còn lại</span>`;
            const risk = plan.risk_level || "medium";
            const label = plan.plan_label || `Phương án ${i + 1}`;
            return `
                <button type="button" role="radio" class="plan-option ${i === currentSelectedPlanIndex ? "is-selected" : ""}"
                        aria-checked="${i === currentSelectedPlanIndex}" data-index="${i}">
                    <span class="plan-option__top">
                        <span class="plan-option__name">${escapeHtml(label)}</span>
                        ${plan.is_recommended ? '<span class="plan-option__badge">Khuyến nghị</span>' : ""}
                    </span>
                    <span class="plan-option__stats">
                        <span><strong>${plan.total_recommended_credits || 0}</strong> TC</span>
                        <span><strong>${plan.total_recommended_count ?? (plan.recommended_courses || []).length}</strong> học phần</span>
                    </span>
                    ${diffHtml}
                    <span class="plan-option__foot">
                        ${plan.risk_label ? `<span class="risk-tag risk-tag--${escapeHtml(risk)}">Rủi ro ${escapeHtml(plan.risk_label)}</span>` : ""}
                        ${v.total ? `<span class="plan-option__valid">✓ ${v.passed}/${v.total} ràng buộc</span>` : ""}
                    </span>
                </button>`;
        }).join("");
        grid.querySelectorAll(".plan-option").forEach(card => {
            card.addEventListener("click", () => {
                currentSelectedPlanIndex = Number(card.dataset.index);
                renderPlanDetail(currentSelectedPlanIndex);
            });
        });
    }

    function renderDecisionBar(plan) {
        const info = document.getElementById("decisionBarInfo");
        if (!info || !plan) return;
        const confirmed = agentResult?.status === "confirmed";
        const v = validationSummary(plan);
        info.innerHTML = `
            <span class="decision-bar__label">${confirmed ? "Đã xác nhận" : "Đang chọn"}</span>
            <strong>${escapeHtml(plan.plan_label || "Kế hoạch đề xuất")}</strong>
            <span class="decision-bar__sep">·</span>
            <span>${plan.total_recommended_credits || 0} tín chỉ</span>
            ${plan.risk_label ? `<span class="decision-bar__sep">·</span><span class="risk-tag risk-tag--${escapeHtml(plan.risk_level || "medium")}">Rủi ro ${escapeHtml(plan.risk_label)}</span>` : ""}
            ${v.total ? `<span class="decision-bar__sep">·</span><span class="plan-option__valid">✓ Hợp lệ ${v.passed}/${v.total}</span>` : ""}
        `;
        if (btnConfirmPlan) {
            setLabel(btnConfirmPlan, confirmed ? "Đã xác nhận" : isAdvisor ? "Chốt kế hoạch & nhận xét" : "Xác nhận phương án");
            btnConfirmPlan.classList.toggle("hidden", !useAgentPlanning);
            btnConfirmPlan.disabled = !agentResult || agentResult.status !== "awaiting_feedback";
        }
    }

    function renderValidationPanel(plan) {
        const panel = document.getElementById("agentValidationPanel");
        const rulesEl = document.getElementById("agentValidationRules");
        if (!panel || !rulesEl) return;
        const v = validationSummary(plan);
        if (!v.total) { panel.classList.add("hidden"); return; }
        panel.classList.remove("hidden");
        const allPass = v.passed === v.total;
        panel.classList.toggle("is-fail", !allPass);
        document.getElementById("agentValidationTitle").textContent = allPass
            ? "Phương án đạt toàn bộ ràng buộc học vụ"
            : `Phương án vi phạm ${v.total - v.passed} ràng buộc học vụ`;
        document.getElementById("agentValidationCount").textContent = `${v.passed}/${v.total}`;
        const arc = document.getElementById("agentValidationArc");
        if (arc) {
            const length = 2 * Math.PI * 18;
            arc.style.strokeDasharray = `${length}`;
            arc.style.strokeDashoffset = `${length * (1 - v.passed / v.total)}`;
        }
        const listed = new Set();
        const groupHtml = RULE_GROUPS.map(group => {
            const rules = group.rules.filter(r => v.rules.includes(r));
            rules.forEach(r => listed.add(r));
            return rules.length ? ruleGroupHtml(group.label, rules, v) : "";
        });
        const rest = v.rules.filter(r => !listed.has(r));
        if (rest.length) groupHtml.push(ruleGroupHtml("Khác", rest, v));
        rulesEl.innerHTML = groupHtml.join("");
    }

    // Presentation-only grouping of the validator's rule IDs.
    const RULE_GROUPS = [
        { label: "Danh mục học phần", rules: ["course_existence", "catalog_credit_match", "duplicate_course"] },
        { label: "Điều kiện học", rules: ["prerequisite", "corequisite", "prior_study", "completed_course_retake"] },
        { label: "Chương trình & đăng ký", rules: ["curriculum_membership", "semester_offering", "elective_quota", "credit_limit"] },
    ];

    function ruleGroupHtml(label, rules, v) {
        return `<div class="validation-group"><span class="validation-group__label">${escapeHtml(label)}</span><div class="validation-group__rules">${
            rules.map(rule => {
                const ok = (v.byRule.get(rule) || "pass") === "pass";
                return `<span class="rule-chip ${ok ? "is-pass" : "is-fail"}" title="${escapeHtml(rule)}">${ok ? "✓" : "✕"} ${escapeHtml(RULE_LABELS[rule] || rule)}</span>`;
            }).join("")}</div></div>`;
    }

    // ---------- Result metrics ----------
    function renderMetrics(data) {
        const courses = data.recommended_courses || [];
        const nextSem = data.next_semester;
        document.getElementById("summaryCount").textContent = courses.length;
        document.getElementById("summaryCredits").textContent = data.total_recommended_credits || 0;

        // Học phần: đúng kỳ khuyến nghị / trễ kỳ / học lại
        const onTerm = nextSem ? courses.filter(c => !c.bridge_for && Number(c.recommended_semester) === nextSem).length : null;
        const late = nextSem ? courses.filter(c => !c.bridge_for && c.recommended_semester && Number(c.recommended_semester) < nextSem).length : null;
        const retake = (data.risk_inputs?.retake_codes || []).filter(code => courses.some(c => c.code === code)).length;
        const facts = [];
        if (onTerm !== null) facts.push(["Đúng kỳ khuyến nghị", `${onTerm}/${courses.filter(c => !c.bridge_for).length}`]);
        if (late) facts.push(["Trễ so với kỳ khuyến nghị", late]);
        facts.push(["Học lại", data.risk_inputs ? retake : (courses.filter(c => c.is_retake).length)]);
        document.getElementById("metricCourseFacts").innerHTML = facts
            .map(([k, val]) => `<li><span>${escapeHtml(k)}</span><strong>${escapeHtml(String(val))}</strong></li>`).join("");

        // Tín chỉ: vị trí trong khoảng [min, max] và vạch mục tiêu
        const min = Number(data.credit_bounds?.min ?? CREDIT_MIN);
        const max = Number(data.credit_bounds?.max ?? CREDIT_MAX);
        const total = Number(data.total_recommended_credits || 0);
        const target = Number(data.target_credits || 0);
        const pct = value => Math.max(0, Math.min(100, ((value - min) / (max - min)) * 100));
        const fill = document.getElementById("creditGaugeFill");
        const targetMark = document.getElementById("creditGaugeTarget");
        fill.style.width = `${total < min ? 0 : pct(total)}%`;
        fill.classList.toggle("is-below", total < min);
        targetMark.style.display = target ? "" : "none";
        targetMark.style.left = `${pct(target)}%`;
        document.getElementById("creditGaugeMin").textContent = `${min}`;
        document.getElementById("creditGaugeMax").textContent = `${max}`;
        document.getElementById("creditGaugeTargetLabel").textContent = target ? `Mục tiêu ${target}` : "";
        let note = `Trong giới hạn đăng ký ${min}–${max} TC.`;
        // Only claim the exemption when the validator's evidence actually records it.
        const exempted = (data.validation?.evidence || []).some(e => e.rule_id === "credit_limit"
            && (e.rule_inputs || []).some(b => b.variable === "min_credit_exemption"));
        if (total < min) note = exempted
            ? `Dưới mức tối thiểu ${min} TC: Validator áp dụng ngoại lệ vì phương án gồm toàn bộ học phần còn đủ điều kiện.`
            : `Dưới mức tối thiểu ${min} TC.`;
        else if (target && total < target) note = `Thấp hơn mục tiêu ${target} TC.`;
        else if (target && total === target) note = `Khớp đúng mục tiêu ${target} TC.`;
        document.getElementById("metricCreditNote").textContent = note;

        const sub = document.getElementById("resultHeadSub");
        if (sub) sub.textContent = data.plan_label ? `Chỉ số của phương án “${data.plan_label}”.` : "Chỉ số của kế hoạch đề xuất.";
    }

    async function generatePlan(randomize = false) {
        if (!studentId) {
            showError("Không tìm thấy mã sinh viên.");
            return;
        }

        showState("loading");
        
        let payload = { student_id: studentId };
        if (randomize) {
            payload.randomize = true;
        }

        if (useAgentPlanning) {
            try {
                const { goal, credits } = readControls();
                agentResult = await window.AgentPlanning.create({ studentId, goal, targetCredits: credits });
                handleAgentResult(agentResult);
                return;
            } catch (err) {
                console.error('Lỗi Agent planning:', err);
                showAgentError(err);
                return;
            }
        }

        fetch("/api/recommendations", {
            method: "POST",
            headers: {
                "Content-Type": "application/json"
            },
            body: JSON.stringify(payload)
        })
        .then(res => res.json())
        .then(data => {
            if (data.success) {
                if (data.data.plans) {
                    currentPlans = data.data.plans;
                } else {
                    currentPlans = [data.data]; // fallback
                }
                currentSelectedPlanIndex = 0;
                
                renderPlanDetail(currentSelectedPlanIndex);
                
                showState("result");
                if (window.UIComponents) {
                    window.UIComponents.showAlert("Kế hoạch học tập đã được tạo thành công!", {type: "success"});
                }
            } else {
                showError(data.error || "Có lỗi không xác định từ máy chủ.");
            }
        })
        .catch(err => {
            console.error("Lỗi khi sinh kế hoạch:", err);
            if (err.name === 'TypeError' && err.message !== 'Failed to fetch') {
                showError("Lỗi xử lý dữ liệu trình duyệt: " + err.message);
            } else {
                showError("Không thể kết nối đến máy chủ. Vui lòng thử lại sau.");
            }
        });
    }

    function handleAgentResult(result) {
        if (result.status !== 'awaiting_feedback' && result.status !== 'confirmed') {
            showError(result.status === 'no_plan_found' ? explainNoPlan(result) : agentStatusMessage(result.status));
            setPipeline('done', result.trace, result.elapsed_seconds,
                result.status === 'no_plan_found' ? 'validate_candidates' : null);
            if (result.status === 'no_plan_found') setStatus('ready', 'Chưa có phương án hợp lệ');
            return;
        }
        currentPlans = window.AgentPlanPresenter.adapt(result);
        if (!currentPlans.length) {
            showError('Agent không tìm được phương án hợp lệ cho dữ liệu hiện tại.');
            return;
        }
        // Default to the plan the ranker recommends; after confirmation, show the confirmed one.
        const preferredId = result.state?.selected_plan_id || result.ranking?.recommended_plan_id;
        currentPlans.forEach(p => { p.is_recommended = p.plan_id === result.ranking?.recommended_plan_id; });
        const preferredIndex = currentPlans.findIndex(p => p.plan_id === preferredId);
        currentSelectedPlanIndex = preferredIndex >= 0 ? preferredIndex : 0;

        renderPlanDetail(currentSelectedPlanIndex);
        setPipeline('done', result.trace, result.elapsed_seconds);
        if (result.status === 'confirmed') setStatus('confirmed', 'Đã xác nhận');
        else setStatus('ready', '');
        showState('result');
        if (result.status !== 'confirmed') {
            window.UIComponents?.showAlert('Agent đã tạo các phương án hợp lệ.', { type: 'success' });
        }
    }

    // Explain a run that ended without a valid plan, using only the validator's
    // reasons and the course space the Agent actually evaluated.
    function explainNoPlan(result) {
        const codes = new Set();
        (result.validations || []).forEach(v => (v.violations || []).forEach(i => codes.add(i.message)));
        (result.errors || result.state?.errors || []).forEach(e => (e.message || '').split(/[:,]\s*/).forEach(c => codes.add(c.trim())));

        const catalog = new Map((result.knowledge_context?.catalog || []).map(c => [c.course_code, Number(c.credits || 0)]));
        const eligible = (result.course_space?.decisions || []).filter(d => d.status !== 'ineligible');
        const eligibleCredits = eligible.reduce((sum, d) => sum + (catalog.get(d.course_code) || 0), 0);
        const policy = result.knowledge_context?.policy_manifest || {};
        const min = policy.credit_min, max = policy.credit_max;

        if (codes.has('CREDIT_BELOW_MINIMUM') && min != null) {
            return `Kỳ tới ${isAdvisor ? 'sinh viên' : 'bạn'} chỉ còn ${eligible.length} học phần đủ điều kiện (tổng ${eligibleCredits} TC), `
                + `thấp hơn mức tối thiểu ${min} TC mỗi học kỳ, nên chưa có phương án đăng ký hợp lệ. `
                + (isAdvisor ? 'Cần xem xét riêng trường hợp này.' : 'Vui lòng liên hệ cố vấn học tập để được xét.');
        }
        if (codes.has('CREDIT_LIMIT_EXCEEDED') && max != null) {
            return `Các phương án đều vượt mức tối đa ${max} TC mỗi học kỳ. Hãy giảm số tín chỉ mục tiêu rồi thử lại.`;
        }
        if (!eligible.length) {
            return 'Hiện không còn học phần nào đủ điều kiện đăng ký cho kỳ tới.' + (isAdvisor ? '' : ' Vui lòng liên hệ cố vấn học tập.');
        }
        return agentStatusMessage('no_plan_found');
    }

    function agentStatusMessage(status) {
        return ({ needs_data: 'Thiếu dữ liệu học tập để tạo kế hoạch.', no_plan_found: 'Không tìm thấy phương án phù hợp với các ràng buộc hiện tại.', failed: 'Agent không thể hoàn tất kế hoạch.' })[status] || `Trạng thái Agent: ${status || 'không xác định'}`;
    }

    function showAgentError(err) {
        if (err.code === 'CONFIRMATION_REFRESH_REQUIRED' || err.code === 'STALE_FEEDBACK' || err.code === 'RUN_REVISION_CONFLICT') {
            showError('Dữ liệu hoặc kế hoạch đã thay đổi. Vui lòng tạo và chọn lại phương án.');
        } else if (['needs_data', 'no_plan_found', 'failed'].includes(err.code)) {
            showError(agentStatusMessage(err.code));
        } else if (err.code === 'MAJOR_MAPPING_UNKNOWN') {
            showError('Ngành trong hồ sơ chưa có trong ontology. Vui lòng liên hệ Phòng Đào tạo.');
        } else if (String(err.details || '').startsWith('PROGRAM_CURRICULUM_MISSING')) {
            showError('Chương trình đào tạo của lớp chưa có khung học phần. Vui lòng liên hệ Phòng Đào tạo.');
        } else if (err.status >= 500 || err.status === 422) {
            showError('Agent không thể hoàn tất kế hoạch. Vui lòng thử lại hoặc liên hệ Phòng Đào tạo.');
        } else showError(err.message || 'Không thể kết nối Agent.');
    }

    async function replanCurrentAgentPlan() {
        if (!agentResult || !currentPlans[currentSelectedPlanIndex]) return generatePlan();
        const selected = currentPlans[currentSelectedPlanIndex];
        const { goal, credits } = readControls();
        const operations = [];
        if (agentResult.request?.goal !== goal) operations.push({ kind: 'change_goal', goal });
        if (Number(agentResult.request?.target_credits) !== credits) operations.push({ kind: 'change_target_credits', target_credits: credits });
        if (!operations.length) {
            window.UIComponents?.showAlert('Hãy đổi mục tiêu hoặc số tín chỉ trước khi điều chỉnh.', { type: 'warning' });
            return;
        }
        showState('loading');
        try {
            agentResult = await window.AgentPlanning.replan(agentResult, {
                ...actor, selectedPlanId: selected.plan_id,
                operations, reason: `${isAdvisor ? 'Cố vấn' : 'Sinh viên'} điều chỉnh mục tiêu kế hoạch.`
            });
            handleAgentResult(agentResult);
        } catch (err) { showAgentError(err); }
    }

    // ---------- Confirmation: review dialog -> final validation -> success panel ----------
    const confirmModal = document.getElementById('confirmPlanModal');
    const btnConfirmFinal = document.getElementById('btnConfirmPlanFinal');
    let lastFocus = null;

    function courseRows(plan) {
        return (plan?.recommended_courses || []).map(c => `
            <li>
                <span class="course-code">${escapeHtml(c.code)}</span>
                <span class="course-name">${escapeHtml(c.name)}</span>
                <span class="course-meta">${escapeHtml(String(c.credits))} TC${c.bridge_for ? ` · Điều kiện để học ${escapeHtml(c.bridge_for)}` : c.recommended_semester ? ` · Kỳ ${escapeHtml(String(c.recommended_semester))}` : ''}</span>
            </li>`).join('');
    }

    function openConfirmModal() {
        const plan = currentPlans[currentSelectedPlanIndex];
        if (!confirmModal || !plan || !agentResult || agentResult.status !== 'awaiting_feedback') return;
        const v = validationSummary(plan);
        document.getElementById('confirmPlanName').textContent = `“${plan.plan_label || 'đề xuất'}”`;
        document.getElementById('confirmPlanStats').innerHTML = `
            <div><strong>${plan.total_recommended_count ?? (plan.recommended_courses || []).length}</strong><span>học phần</span></div>
            <div><strong>${plan.total_recommended_credits || 0}</strong><span>tín chỉ</span></div>
            <div><strong class="risk-text--${escapeHtml(plan.risk_level || 'medium')}">${escapeHtml(plan.risk_label || '–')}</strong><span>rủi ro</span></div>
            <div><strong class="ok-text">${v.total ? `${v.passed}/${v.total}` : '–'}</strong><span>ràng buộc đạt</span></div>`;
        document.getElementById('confirmPlanCourses').innerHTML = courseRows(plan);
        setLabel(btnConfirmFinal, 'Xác nhận phương án');
        btnConfirmFinal.disabled = false;
        lastFocus = document.activeElement;
        confirmModal.classList.remove('hidden');
        document.body.style.overflow = 'hidden';
        btnConfirmFinal.focus({ preventScroll: true });
    }

    function closeConfirmModal() {
        if (!confirmModal || confirmModal.classList.contains('hidden')) return;
        confirmModal.classList.add('hidden');
        document.body.style.overflow = '';
        lastFocus?.focus?.();
    }

    confirmModal?.querySelectorAll('[data-close-confirm]').forEach(el => el.addEventListener('click', closeConfirmModal));
    document.addEventListener('keydown', e => { if (e.key === 'Escape') closeConfirmModal(); });

    function shortHash(value) {
        const text = String(value || '');
        return text ? text.replace(/^sha256:/, '').slice(0, 12) : '–';
    }

    function renderConfirmedPanel(plan) {
        const panel = document.getElementById('planConfirmedPanel');
        if (!panel) return;
        const confirmed = agentResult?.status === 'confirmed' && plan;
        panel.classList.toggle('hidden', !confirmed);
        if (!confirmed) return;
        const termEl = document.querySelector('.agent-term__item--target dd');
        const term = termEl ? [termEl.firstChild?.textContent.trim(), termEl.querySelector('small')?.textContent.trim()]
            .filter(Boolean).join(' · ') : '';
        document.getElementById('planConfirmedTitle').textContent = `Phương án “${plan.plan_label || 'đề xuất'}” đã được xác nhận`;
        document.getElementById('planConfirmedSub').textContent =
            `${(plan.recommended_courses || []).length} học phần · ${plan.total_recommended_credits || 0} tín chỉ`
            + (term ? ` · ${term}` : '') + (plan.risk_label ? ` · Rủi ro ${plan.risk_label}` : '');
        document.getElementById('planConfirmedCourses').innerHTML = courseRows(plan);
        const state = agentResult.state || {};
        const versions = state.knowledge_versions || {};
        const confirmedAt = state.updated_at ? new Date(state.updated_at).toLocaleString('vi-VN') : '–';
        const rows = [
            ['Thời điểm', confirmedAt],
            ['Mã lượt chạy', String(agentResult.run_id || '–').slice(-12)],
            ['Bộ kiểm định', plan.validation?.validator_version || '–'],
            ['Phiên bản ontology', shortHash(versions.ontology_version)],
            ['Mã kiểm định cuối', shortHash(state.final_validation_hash)],
        ];
        document.getElementById('planConfirmedTrace').innerHTML = rows
            .map(([k, val]) => `<div><dt>${escapeHtml(k)}</dt><dd>${escapeHtml(val)}</dd></div>`).join('');
    }

    async function confirmCurrentAgentPlan() {
        const selected = currentPlans[currentSelectedPlanIndex];
        if (!agentResult || !selected) return;
        btnConfirmPlan.disabled = true;
        btnConfirmFinal.disabled = true;
        setLabel(btnConfirmFinal, 'Đang kiểm định lại…');
        try {
            agentResult = await window.AgentPlanning.confirm(agentResult, {
                ...actor, selectedPlanId: selected.plan_id,
            });
            closeConfirmModal();
            handleAgentResult(agentResult);
            if (agentResult.status === 'confirmed') {
                const panel = document.getElementById('planConfirmedPanel');
                panel?.scrollIntoView({ behavior: 'smooth', block: 'start' });
                panel?.focus({ preventScroll: true });
                window.UIComponents?.showAlert('Đã xác nhận phương án học tập.', { type: 'success' });
            } else if (agentResult.confirmation_refresh_required) {
                window.UIComponents?.showAlert('Dữ liệu đã thay đổi, Agent đã sinh lại phương án. Vui lòng chọn lại.', { type: 'warning' });
            }
        } catch (err) { closeConfirmModal(); showAgentError(err); }
        finally {
            if (agentResult?.status === 'awaiting_feedback') btnConfirmPlan.disabled = false;
            btnConfirmFinal.disabled = false;
            setLabel(btnConfirmFinal, 'Xác nhận phương án');
        }
    }

    btnConfirmFinal?.addEventListener('click', confirmCurrentAgentPlan);
    document.getElementById('btnConfirmedPrint')?.addEventListener('click', () => window.print());
    document.getElementById('btnConfirmedDetail')?.addEventListener('click', () =>
        document.getElementById('planDetailSection')?.scrollIntoView({ behavior: 'smooth', block: 'start' }));



    function showError(msg) {
        errorMessage.textContent = msg;
        showState("error");
    }

    function formatReasonSentence(reasons) {
        if (!reasons || reasons.length === 0) return "-";
        let text = reasons.join(", ");
        text = text.replace(/học phần/gi, "học phần");
        text = text.charAt(0).toUpperCase() + text.slice(1);
        if (!text.endsWith('.')) {
            text += '.';
        }
        return text;
    }

    function getStatusHtml(course, nextSem) {
        if (course.bridge_for && !course.is_retake) {
            return `<span class="status-badge status-semester">Điều kiện</span>`;
        }
        if (course.is_retake) {
            return `<span class="status-badge status-retake">Học lại</span>`;
        } else if (course.recommended_semester) {
            if (nextSem && course.recommended_semester < nextSem) {
                return `<span class="status-badge status-delayed">Kỳ ${course.recommended_semester}</span>`;
            }
            return `<span class="status-badge status-semester">Kỳ ${course.recommended_semester}</span>`;
        }
        return `<span class="status-badge status-semester">Mở rộng</span>`;
    }

    const PRIORITY_TIER_LABELS = {
        retake: "Nhóm học lại",
        unlock_chain: "Nhóm mở khóa chuỗi học phần",
        mandatory_overdue: "Bắt buộc, đã trễ kỳ",
        mandatory_on_time: "Bắt buộc, đúng kỳ",
        mandatory_ahead: "Bắt buộc, học trước",
        program_elective_due: "Tự chọn theo khung, đến kỳ",
        elective: "Tự chọn",
        other: "Khác",
    };
    const fmtScore = n => Math.round(n).toLocaleString("vi-VN");

    function courseScore(course) {
        const v = course.total_priority_score ?? course.heuristic_score;
        return typeof v === "number" && Number.isFinite(v) ? v : null;
    }

    function priorityScoreHtml(course) {
        const score = courseScore(course);
        if (score === null) return "";
        return `<div class="exp-score" title="Điểm engine dùng để xếp thứ tự ưu tiên chọn học phần"><span class="exp-score-label">Điểm ưu tiên</span><strong>${fmtScore(score)}</strong></div>`;
    }

    // Breakdown of the engine's priority score (tier + debt + link + delay + semester).
    function priorityBreakdownHtml(course) {
        const c = course.priority_components;
        if (!c || courseScore(course) === null) return "";
        const parts = [];
        if (c.tier) parts.push([PRIORITY_TIER_LABELS[course.priority_tier] || "Nhóm ưu tiên", c.tier, "tier"]);
        else if (course.priority_tier) parts.push([PRIORITY_TIER_LABELS[course.priority_tier] || "Nhóm ưu tiên", 0, "tier"]);
        if (c.debt) parts.push(["Học phần nợ", c.debt]);
        if (c.delay) parts.push(["Trễ kỳ khuyến nghị", c.delay]);
        if (c.link) parts.push(["Mở khóa học phần sau", c.link]);
        if (c.semester) parts.push([c.semester >= 500 ? "Mở đúng học kỳ" : "Mở cả hai học kỳ", c.semester]);
        if (!parts.length) return "";
        return `<ul class="exp-priority" aria-label="Thành phần điểm ưu tiên">${parts.map(([label, value, kind]) =>
            `<li class="exp-priority__item${kind ? " exp-priority__item--" + kind : ""}"><span>${escapeHtml(label)}</span><b>+${fmtScore(value)}</b></li>`
        ).join("")}</ul>`;
    }

    function courseRowHtml(course, index, nextSem, kind) {
        const reasonsText = course.reason_text || formatReasonSentence(course.reasons);
        const tag = kind === "planned"
            ? `<span class="course-tag course-tag--planned">Được gợi ý</span>`
            : kind === "ahead"
                ? `<span class="course-tag">Học vượt</span>`
                : `<span class="course-tag">Có thể thay</span>`;
        const bridgeTag = course.bridge_for
            ? ` <span class="course-tag course-tag--bridge" title="Ngoài CTĐT, không tính vào tổng tín chỉ CTĐT">Học phần điều kiện</span>` : "";
        return `
            <td style="text-align: center; vertical-align: middle;">${index}</td>
            <td class="font-bold" style="text-align: center; vertical-align: middle;">
                ${escapeHtml(course.code)}
                <button class="no-print" onclick="window.openPrerequisiteModal('${escapeHtml(course.code)}')" style="border:none; background:none; cursor:pointer; color:#3b82f6; margin-left:4px;" title="Xem chuỗi học phần">🔗</button>
            </td>
            <td style="vertical-align: middle;"><div class="course-name">${escapeHtml(course.name)}</div>${tag}${bridgeTag}</td>
            <td style="text-align: center; vertical-align: middle;">${course.credits}</td>
            <td style="text-align: center; vertical-align: middle;">${getStatusHtml(course, nextSem)}</td>
            <td style="vertical-align: middle; text-align: left;">${escapeHtml(reasonsText) || "-"}</td>`;
    }

    // One table: the selected plan's courses first, then the other eligible
    // courses the student could swap in.  Filter buttons narrow the view.
    function renderCourseTable(planned, eligible, nextSem) {
        const tbody = document.getElementById("recommendedTableBody");
        const table = document.getElementById("courseTable");
        if (!tbody) return;
        const plannedCodes = new Set(planned.map(c => c.code));
        const rest = eligible.filter(c => !plannedCodes.has(c.code));
        // Chỉ được thay khi cùng nhóm học phần và cùng học kỳ khuyến nghị với một học phần trong phương án;
        // học phần đủ điều kiện nhưng khác học kỳ khuyến nghị (xếp sau) thuộc diện học vượt.
        const slotKey = c => `${c.group_key || ""}|${c.recommended_semester ?? ""}`;
        const plannedSlots = new Set(planned.map(slotKey));
        const others = rest.filter(c => plannedSlots.has(slotKey(c)));
        const ahead = rest.filter(c => !plannedSlots.has(slotKey(c)) && nextSem && c.recommended_semester > nextSem);
        // Bảng hiển thị theo mã học phần; thứ tự ưu tiên vẫn dùng cho các phần khác của trang.
        const byCode = (a, b) => String(a.code || "").localeCompare(String(b.code || ""), undefined, { numeric: true });
        planned = [...planned].sort(byCode);
        others.sort(byCode);
        ahead.sort(byCode);
        const plannedCredits = planned.reduce((sum, c) => sum + (Number(c.credits) || 0), 0);
        const set = (id, v) => { const el = document.getElementById(id); if (el) el.textContent = v; };
        set("courseFilterPlannedCount", planned.length);
        set("courseFilterOtherCount", others.length);
        set("courseFilterAheadCount", ahead.length);
        set("courseTableSummary", planned.length
            ? `Phương án đang chọn gồm ${planned.length} học phần · ${plannedCredits} tín chỉ. ${others.length ? `Còn ${others.length} học phần cùng nhóm và cùng học kỳ khuyến nghị có thể thay thế.` : "Không có học phần nào cùng nhóm và cùng học kỳ khuyến nghị để thay thế."}${ahead.length ? ` Có ${ahead.length} học phần mở sớm hơn khuyến nghị (học vượt).` : ""}`
            : "Chưa có học phần nào trong phương án.");

        tbody.innerHTML = "";
        const add = (course, i, kind) => {
            const tr = document.createElement("tr");
            tr.className = `course-row course-row--${kind === "planned" ? "planned" : kind === "ahead" ? "ahead" : "other"}`;
            tr.innerHTML = courseRowHtml(course, i, nextSem, kind);
            tbody.appendChild(tr);
        };
        planned.forEach((c, i) => add(c, i + 1, "planned"));
        others.forEach((c, i) => add(c, i + 1, "other"));
        ahead.forEach((c, i) => add(c, i + 1, "ahead"));
        if (!planned.length && !others.length && !ahead.length) {
            tbody.innerHTML = `<tr><td colspan="6" class="text-center text-muted">Không có học phần nào đủ điều kiện đăng ký trong lúc này.</td></tr>`;
        } else {
            // Tab rỗng vẫn cần một dòng thông báo; bộ lọc CSS ẩn/hiện dòng này theo loại như các dòng khác.
            const addEmpty = (kind, title, hint) => tbody.insertAdjacentHTML("beforeend",
                `<tr class="course-row course-row--${kind} course-row--empty"><td colspan="6"><strong>${title}</strong><span>${hint}</span></td></tr>`);
            if (!planned.length) addEmpty("planned", "Chưa có học phần nào được gợi ý", "Phương án đang chọn không có học phần nào.");
            if (!others.length) addEmpty("other", "Không có học phần nào để thay thế", "Không còn học phần đủ điều kiện nào cùng nhóm và cùng học kỳ khuyến nghị với các học phần được gợi ý.");
            if (!ahead.length) addEmpty("ahead", "Không có học phần học vượt", "Không còn học phần đủ điều kiện nào khác thuộc học kỳ khuyến nghị sau học kỳ tới.");
        }
        if (table && !table.dataset.filter) table.dataset.filter = "planned";
    }

    document.querySelectorAll("[data-course-filter]").forEach(btn => {
        btn.addEventListener("click", () => {
            const table = document.getElementById("courseTable");
            if (table) table.dataset.filter = btn.dataset.courseFilter;
            document.querySelectorAll("[data-course-filter]").forEach(b => {
                const on = b === btn;
                b.classList.toggle("is-active", on);
                b.setAttribute("aria-checked", on ? "true" : "false");
            });
        });
    });

    function sortCourses(courses, nextSemester) {
        if (!courses) return [];
        return [...courses].sort((a, b) => {
            const scoreA = a.total_priority_score || 0;
            const scoreB = b.total_priority_score || 0;
            if (scoreA !== scoreB) {
                return scoreB - scoreA; // Giảm dần
            }
            // Nếu cùng độ ưu tiên, sắp xếp theo mã học phần
            return (a.code || "").localeCompare(b.code || "");
        });
    }

    window.showExcludedCoursesByRule = function(rule) {
        const section = document.getElementById('excludedCoursesSection');
        const tbody = document.getElementById('excludedCoursesList');
        const detail = document.getElementById('excludedCoursesDetail');
        const detailHint = document.getElementById('excludedDetailHint');
        const toggleBtn = document.getElementById('toggleExcludedCoursesBtn');
        const summaryGrid = document.getElementById('excludedSummaryGrid');
        if (!section || !tbody || !detail || !detailHint || !toggleBtn || !summaryGrid) return;

        let list = [];
        try {
            list = JSON.parse(section.dataset.excludedCourses || '[]');
        } catch (error) {
            list = [];
        }

        const ruleMeta = {
            prerequisite: 'Thiếu tiên quyết',
            open_semester: 'Sai kỳ mở học phần',
            recommended_semester: 'Chưa đến kỳ khuyến nghị',
            specialization: 'Chuyên ngành chưa xét/không khớp',
            major: 'Không thuộc ngành học',
            already_passed: 'Đã hoàn thành',
            noise_course: 'Ngoài phạm vi gợi ý',
            national_defense: 'Giáo dục quốc phòng',
            elective_quota: 'Nhóm học phần tự chọn đã hoàn thành',
            max_credits: 'Vượt giới hạn tín chỉ',
            corequisite: 'Thiếu học phần song hành',
            forced_semester: 'Sai ràng buộc học kỳ',
            course_credit_limit: 'Tín chỉ học phần quá lớn',
            english_level_waived: 'Được miễn vì đã học bậc tiếng Anh cao hơn',
            graduation_debt: 'Còn nợ học phần, chưa xét học phần tốt nghiệp',
            not_in_program: 'Không thuộc CTĐT của sinh viên',
        };

        const detailList = list
            .filter(course => ((course.failed_rules || [])[0] || 'other') === rule)
            .sort((a, b) => (a.code || "").localeCompare(b.code || ""));
            
        tbody.innerHTML = '';
        detailList.forEach((course, index) => {
            const row = document.createElement('tr');
            row.innerHTML = `
                <td style="text-align: center; vertical-align: middle;">${index + 1}</td>
                <td class="font-bold" style="text-align: center; vertical-align: middle;">${escapeHtml(course.code || '-')}</td>
                <td style="vertical-align: middle;">${escapeHtml(course.name || '-')}</td>
                <td style="vertical-align: middle; text-align: left;">${escapeHtml((course.reasons || []).join(', ') || '-')}</td>
            `;
            tbody.appendChild(row);
        });

        // Update chips styling
        summaryGrid.querySelectorAll('.ui-chip').forEach(chip => {
            chip.classList.toggle('is-active', chip.dataset.rule === rule);
        });
        section.dataset.selectedRule = rule;
        detail.style.display = 'block';
        detailHint.style.display = 'block';
        detailHint.textContent = `${ruleMeta[rule] || rule}: ${detailList.length} học phần`;
        toggleBtn.style.display = 'inline-block';
        toggleBtn.textContent = 'Ẩn chi tiết';
    };

    window.toggleExcludedCoursesDetail = function() {
        const detail = document.getElementById('excludedCoursesDetail');
        const toggleBtn = document.getElementById('toggleExcludedCoursesBtn');
        const detailHint = document.getElementById('excludedDetailHint');
        const section = document.getElementById('excludedCoursesSection');
        const summaryGrid = document.getElementById('excludedSummaryGrid');
        if (!detail || !toggleBtn || !detailHint || !section || !summaryGrid) return;

        detail.style.display = 'none';
        detailHint.style.display = 'none';
        toggleBtn.style.display = 'none';
        section.dataset.selectedRule = '';
        summaryGrid.querySelectorAll('.ui-chip').forEach(chip => {
            chip.classList.remove('is-active');
        });
    };

    function renderExcludedCourses(courses) {
        const section = document.getElementById('excludedCoursesSection');
        const countEl = document.getElementById('excludedCoursesCount');
        const tbody = document.getElementById('excludedCoursesList');
        const empty = document.getElementById('excludedEmptyState');
        const detail = document.getElementById('excludedCoursesDetail');
        const toggleBtn = document.getElementById('toggleExcludedCoursesBtn');
        const summaryGrid = document.getElementById('excludedSummaryGrid');
        const detailHint = document.getElementById('excludedDetailHint');
        if (!section || !countEl || !tbody || !empty || !detail || !toggleBtn || !summaryGrid || !detailHint) return;

        const hiddenRules = new Set(['noise_course', 'major']);
        const list = (Array.isArray(courses) ? courses : []).filter(course => {
            const rule = (course.failed_rules || [])[0] || 'other';
            return !hiddenRules.has(rule);
        });
        
        section.dataset.excludedCourses = JSON.stringify(list);
        section.dataset.selectedRule = '';
        countEl.textContent = String(list.length);
        tbody.innerHTML = '';
        summaryGrid.innerHTML = '';
        detail.style.display = 'none';
        detailHint.style.display = 'none';
        toggleBtn.textContent = 'Ẩn chi tiết';

        if (!list.length) {
            empty.style.display = 'block';
            toggleBtn.style.display = 'none';
            section.style.display = 'block';
            return;
        }

        const ruleMeta = {
            prerequisite: { label: 'Thiếu tiên quyết', className: 'red' },
            open_semester: { label: 'Sai kỳ mở học phần', className: 'purple' },
            recommended_semester: { label: 'Chưa đến kỳ khuyến nghị', className: 'green' },
            specialization: { label: 'Chuyên ngành chưa xét/không khớp', className: 'blue' },
            major: { label: 'Không thuộc ngành học', className: 'pink' },
            already_passed: { label: 'Đã hoàn thành', className: 'gray' },
            noise_course: { label: 'Ngoài phạm vi gợi ý', className: 'gray' },
            national_defense: { label: 'Giáo dục quốc phòng', className: 'teal' },
            elective_quota: { label: 'Nhóm tự chọn đã hoàn thành', className: 'cyan' },
            max_credits: { label: 'Vượt giới hạn tín chỉ', className: 'indigo' },
            corequisite: { label: 'Thiếu học phần song hành', className: 'amber' },
            forced_semester: { label: 'Sai ràng buộc học kỳ', className: 'orange' },
            course_credit_limit: { label: 'Tín chỉ quá lớn', className: 'rose' },
            english_level_waived: { label: 'Được miễn vì đã học bậc tiếng Anh cao hơn', className: 'gray' },
            graduation_debt: { label: 'Còn nợ học phần, chưa xét học phần tốt nghiệp', className: 'orange' },
            not_in_program: { label: 'Không thuộc CTĐT của sinh viên', className: 'pink' },
        };

        const countsByRule = {};
        list.forEach(course => {
            const rule = (course.failed_rules || [])[0] || 'other';
            countsByRule[rule] = (countsByRule[rule] || 0) + 1;
        });

        summaryGrid.innerHTML = Object.entries(countsByRule).map(([rule, count]) => {
            const meta = ruleMeta[rule] || { label: rule, className: 'normal' };
            return `
                <button type="button" class="ui-chip ui-chip--${meta.className}" data-rule="${escapeHtml(rule)}" onclick="showExcludedCoursesByRule('${escapeHtml(rule)}')">
                    ${escapeHtml(meta.label)} <span class="ui-chip__count">${count}</span>
                </button>
            `;
        }).join('');

        empty.style.display = 'none';
        toggleBtn.style.display = 'none';
        section.style.display = 'block';
    }

    function renderPlanDetail(index) {
        const data = currentPlans[index];
        if (!data) return;
        currentPlanData = data; // for backward compatibility

        renderPlanOptions();
        renderDecisionBar(data);
        renderConfirmedPanel(data);
        renderValidationPanel(data);

        // 1. Thống kê (Summary Cards)
        renderMetrics(data);

        // Sắp xếp dữ liệu trước khi render
        const nextSem = data.next_semester || 99;
        const sortedRecommended = sortCourses(data.recommended_courses, nextSem);
        const sortedEligible = sortCourses(data.eligible_courses, nextSem);
        
        // Print Summary Text
        let countRetake = 0;
        let countCompulsory = 0;
        sortedRecommended.forEach(course => {
            if (course.is_retake) countRetake++;
            let r_list = course.reasons;
            if (typeof r_list === 'string') r_list = [r_list];
            if (Array.isArray(r_list) && r_list.some(r => r && r.toLowerCase().includes("bắt buộc"))) {
                countCompulsory++;
            }
        });
        
        const printSummary = document.getElementById("printSummaryText");
        if (printSummary) {
            printSummary.innerHTML = `
                <ul style="margin-bottom: 16px; padding-left: 24px; list-style-type: disc; line-height: 1.8;">
                    <li><strong>Học kì đề xuất:</strong> ${nextSem === 99 ? '-' : nextSem}</li>
                    <li><strong>Tổng số học phần gợi ý:</strong> ${sortedRecommended.length} học phần</li>
                    <li><strong>Tổng số tín chỉ:</strong> ${data.total_recommended_credits || 0} tín chỉ</li>
                    <li><strong>Học phần bắt buộc:</strong> ${countCompulsory}</li>
                    <li><strong>Học phần học lại:</strong> ${countRetake}</li>
                </ul>
            `;
        }

        // 2. Một bảng duy nhất: học phần trong phương án + học phần đủ điều kiện còn lại
        renderCourseTable(sortedRecommended, sortedEligible, nextSem);
        const expGrid = document.getElementById("explanationGrid");
        expGrid.innerHTML = "";
        
        if (sortedRecommended.length > 0) {
            sortedRecommended.forEach((course, index) => {
                if (!course.reason_text && course.recommended_semester && nextSem && course.recommended_semester < nextSem) {
                    if (!course.reasons) course.reasons = [];
                    if (!course.reasons.includes("Học phần bị trễ so với học kỳ khuyến nghị")) {
                        course.reasons.push("Học phần bị trễ so với học kỳ khuyến nghị");
                    }
                }
                
                const statusHtml = getStatusHtml(course, nextSem);
                
                let formattedBadges = (course.reasons || []).map(r => r.replace(/học phần/gi, 'học phần'));
                const reasonsBadges = formattedBadges.map(r => `<span class="reason-badge">${escapeHtml(r)}</span>`).join("");
                
                // Render Explanation Card
                const card = document.createElement("div");
                card.className = "exp-card";
                card.innerHTML = `
                    <div class="exp-card-header">
                        <span class="exp-code">${escapeHtml(course.code)}</span>
                        <span class="exp-name" title="${escapeHtml(course.name)}">${escapeHtml(course.name)}</span>
                        <span class="exp-credits">${course.credits} TC</span>
                    </div>
                    <div class="exp-meta">
                        ${statusHtml}
                        ${priorityScoreHtml(course)}
                    </div>
                    ${priorityBreakdownHtml(course)}
                    <div class="exp-reasons-title">Lý do chọn:</div>
                    <div class="exp-reasons-container">${reasonsBadges || "-"}</div>
                `;
                expGrid.appendChild(card);
            });
        } else {
            expGrid.innerHTML = `<div class="text-muted">Không có dữ liệu.</div>`;
        }

        // Bỏ render Phân tích độ khó theo yêu cầu
        const difficultyContainer = document.getElementById("difficultyAnalysisContainer");
        if (difficultyContainer) {
            difficultyContainer.style.display = 'none';
            difficultyContainer.innerHTML = '';
        }

        // 4. Danh sách học phần bị loại (Render bằng hàm mới)
        if (data.excluded_courses) {
            renderExcludedCourses(data.excluded_courses);
        } else {
            const excludedSection = document.getElementById('excludedCoursesSection');
            if (excludedSection) excludedSection.style.display = 'none';
        }

        // Print Date (Removed)
        // const today = new Date();
        // const dateStr = `Ngày ${today.getDate().toString().padStart(2, '0')} tháng ${(today.getMonth() + 1).toString().padStart(2, '0')} năm ${today.getFullYear()}`;
        // document.getElementById("printDateString").innerHTML = `<i>${dateStr}</i>`;
    }

    // Event Listeners
    btnGeneratePlan.addEventListener("click", () => generatePlan(false));
    btnWelcomeGenerate?.addEventListener("click", () => btnGeneratePlan.click());
    btnRetryPlan.addEventListener("click", () => generatePlan(false));

    btnGenerateAlternative.addEventListener("click", () => {
        if (!currentPlanData) {
            if(window.UIComponents) window.UIComponents.showAlert("Vui lòng sinh kế hoạch trước.", {type: "warning"});
            return;
        }
        if (useAgentPlanning) replanCurrentAgentPlan();
        else generatePlan(true);
    });
    btnConfirmPlan?.addEventListener('click', () => {
        if (isAdvisor) window.AdvisorWorkspace.startConsultation(studentId, container.dataset.accountName, currentPlans[currentSelectedPlanIndex]);
        else openConfirmModal();
    });

    btnPrintPlan.addEventListener("click", () => {
        window.print();
    });

    // Auto-generate on load
    // if (studentId) {
    //     generatePlan();
    // }
});

// Modal Chuỗi tiên quyết (Global Scope)
window.closePrerequisiteModal = function() {
    const modal = document.getElementById("prerequisiteModal");
    if(modal) modal.style.display = 'none';
    document.body.style.overflow = '';
};

window.openPrerequisiteModal = function(courseCode) {
    const modal = document.getElementById("prerequisiteModal");
    const body = document.getElementById("prerequisiteModalBody");
    const container = document.getElementById("planPageContainer");
    const studentId = container ? container.dataset.studentId : null;
    if(!modal || !body || !studentId) return;

    modal.style.display = 'flex';
    document.body.style.overflow = 'hidden';
    body.innerHTML = `<div style="text-align: center; padding: 20px; color: #6b7280;">Đang phân tích đồ thị học phần...</div>`;

    fetch(`/api/courses/${courseCode}/prerequisite-chain?student_id=${studentId}`)
        .then(r => r.json())
        .then(res => {
            if(res.success && res.data) {
                renderPrerequisiteTimeline(res.data, body);
            } else {
                body.innerHTML = `<div style="color: #ef4444; text-align: center; padding: 20px;">Lỗi: ${res.error || 'Không thể lấy dữ liệu'}</div>`;
            }
        })
        .catch(err => {
            body.innerHTML = `<div style="color: #ef4444; text-align: center; padding: 20px;">Lỗi kết nối máy chủ.</div>`;
        });
};

document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
        const modal = document.getElementById("prerequisiteModal");
        if (modal && modal.style.display !== 'none') {
            window.closePrerequisiteModal();
        }
    }
});

function renderPrerequisiteTimeline(data, container) {
    let html = `
        <div style="margin-bottom: 24px;">
            <h4 style="margin:0 0 12px 0; color: #111827; font-size: 16px;">Mục tiêu: <span style="color: #2563eb;">${escapeHtml(data.target_course.course_name)} (${escapeHtml(data.target_course.course_code)})</span></h4>
            <div style="font-size: 14px; padding: 12px 16px; background: #eff6ff; color: #1d4ed8; border-radius: 6px; border-left: 4px solid #3b82f6;">
                <strong>💡 Chỉ dẫn:</strong> ${escapeHtml(data.guidance)}
            </div>
        </div>
        <div class="timeline-container" style="position: relative; margin-left: 14px; padding-left: 24px; border-left: 2px solid #e5e7eb;">
    `;

    const statusColors = {
        'completed': { icon: '✅', color: '#059669', bg: '#ecfdf5', border: '#34d399' },
        'failed': { icon: '❌', color: '#dc2626', bg: '#fef2f2', border: '#f87171' },
        'available': { icon: '⭐', color: '#d97706', bg: '#fffbeb', border: '#fbbf24' },
        'locked': { icon: '🔒', color: '#4b5563', bg: '#f3f4f6', border: '#d1d5db' }
    };

    if (!data.prerequisite_chain || data.prerequisite_chain.length === 0) {
        container.innerHTML = html + `
            <div style="color: #6b7280; font-size: 14px;">Học phần này không có học phần tiên quyết hoặc cấu trúc đồ thị chưa được định nghĩa đầy đủ.</div>
        </div>`;
        return;
    }

    data.prerequisite_chain.forEach((item, index) => {
        const isTarget = item.course_code === data.target_course.course_code;
        const style = statusColors[item.status] || statusColors['locked'];
        const isCritical = item.course_code === data.critical_course;
        
        let highlightStyle = '';
        if (isTarget) {
            highlightStyle = 'box-shadow: 0 0 0 2px #fbbf24, 0 8px 16px rgba(245, 158, 11, 0.15); border-color: #fbbf24; transform: scale(1.02); z-index: 11;';
        } else if (isCritical) {
            highlightStyle = 'box-shadow: 0 0 0 2px #f87171, 0 4px 6px -1px rgba(0, 0, 0, 0.1);';
        }

        html += `
            <div class="timeline-item" style="position: relative; margin-bottom: ${index === data.prerequisite_chain.length - 1 ? '0' : '20px'};">
                <div class="timeline-dot" style="position: absolute; left: -36px; top: 12px; width: 22px; height: 22px; border-radius: 50%; background: white; border: 2px solid ${style.border}; display: flex; align-items: center; justify-content: center; font-size: 12px; z-index: 12;">
                    ${style.icon}
                </div>
                <div class="timeline-content" style="background: ${isTarget ? '#fffbf0' : style.bg}; border: 1px solid ${style.border}; border-radius: 8px; padding: 12px 16px; transition: all 0.2s; ${highlightStyle}">
                    <div style="display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 6px;">
                        <strong style="color: ${style.color}; font-size: 15px; display: flex; align-items: center; flex-wrap: wrap; gap: 8px;">
                            <span>${escapeHtml(item.course_name)} (${escapeHtml(item.course_code)})</span>
                            ${isTarget ? '<span style="font-size: 11px; padding: 3px 8px; border-radius: 999px; background: linear-gradient(135deg, #f59e0b, #ea580c); color: white; font-weight: 700; text-transform: uppercase; letter-spacing: 0.5px; box-shadow: 0 2px 4px rgba(234, 88, 12, 0.3);">⭐ Mục tiêu</span>' : ''}
                        </strong>
                        <span style="font-size: 12px; background: white; padding: 2px 6px; border-radius: 4px; border: 1px solid #e5e7eb; white-space: nowrap; margin-left: 8px;">${item.credits} TC</span>
                    </div>
                    <div style="font-size: 13px; color: ${style.color}; font-weight: 500;">
                        Trạng thái: ${escapeHtml(item.message)}
                    </div>
                    ${item.prerequisites && item.prerequisites.length > 0 ? `<div style="font-size: 12px; color: #6b7280; margin-top: 6px;">Tiên quyết: ${escapeHtml(item.prerequisites.join(', '))}</div>` : ''}
                </div>
            </div>
        `;
    });

    html += `</div>`;
    container.innerHTML = html;
}
