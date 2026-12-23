/* Maps the Agent's auditable contracts into the legacy rendering model. */
window.AgentPlanPresenter = (function () {
    const label = { safe: 'An toàn', balanced: 'Cân bằng', accelerated: 'Tăng tốc' };
    const riskLabel = { low: 'Thấp', medium: 'Trung bình', high: 'Cao' };
    function indexBy(items, key) { return new Map((items || []).map(item => [item[key], item])); }

    // Nhãn dễ hiểu của luật đã khiến học phần chưa được đề xuất (cùng bộ nhãn với
    // backend/app/services/recommendation/plain_reasons.py). Luật lạ: "Lý do khác", không in mã luật.
    const RULE_LABELS = {
        prerequisite: 'Chưa đạt môn tiên quyết', corequisite: 'Phải học cùng môn khác',
        open_semester: 'Học kỳ tới không mở lớp', recommended_semester: 'Chưa đến học kỳ của môn',
        specialization: 'Học phần chuyên ngành khác', elective_quota: 'Nhóm tự chọn đã đủ',
        already_passed: 'Đã học đạt', english_level_waived: 'Được miễn bậc tiếng Anh',
        national_defense: 'Giáo dục quốc phòng (đăng ký riêng)', not_in_program: 'Không thuộc chương trình đào tạo',
        not_in_curriculum: 'Không thuộc chương trình đào tạo', major: 'Không thuộc ngành học',
        archived_course: 'Ngừng mở đăng ký', forced_semester: 'Chỉ học ở học kỳ quy định',
        graduation_debt: 'Còn nợ môn, chưa xét học phần tốt nghiệp', course_credit_limit: 'Số tín chỉ quá lớn',
        max_credits: 'Vượt số tín chỉ của kế hoạch', noise_course: 'Ngoài phạm vi gợi ý',
    };
    function ruleLabel(rule) { return RULE_LABELS[rule] || 'Lý do khác'; }

    // Courses the Agent's course space marked eligible/conditional for the target term.
    function eligibleCourses(result, catalog, plannedCodes, groupOf, bridgeFor) {
        return (result?.course_space?.decisions || [])
            .filter(d => d.status === 'eligible' || d.status === 'conditional')
            .map(d => {
                const info = catalog.get(d.course_code) || {};
                const reasons = [];
                let reasonText;
                if (d.status === 'conditional' && (d.conditional_bundle || []).length) {
                    reasons.push(`Cần đăng ký kèm ${d.conditional_bundle.join(', ')}`);
                    reasonText = `Đăng ký được nếu học kèm ${d.conditional_bundle.join(', ')}.`;
                } else {
                    reasons.push('Đủ điều kiện đăng ký');
                    reasonText = plannedCodes.has(d.course_code)
                        ? 'Đủ điều kiện đăng ký và đã có trong phương án đang chọn.'
                        : 'Đủ điều kiện đăng ký nhưng chưa được xếp vào phương án này; có thể đổi với một môn cùng nhóm trong phương án.';
                }
                if (plannedCodes.has(d.course_code)) reasons.push('Có trong phương án đang chọn');
                const bridge = bridgeFor(d.course_code);
                if (bridge) reasonText = `Học phần điều kiện để học ${bridge}. ${reasonText}`;
                return {
                    bridge_for: bridge,
                    code: d.course_code, course_code: d.course_code,
                    name: info.course_name || d.course_code, course_name: info.course_name || d.course_code,
                    credits: info.credits ?? '-', recommended_semester: info.recommended_semester ?? null,
                    reasons, reason_text: reasonText, eligibility_status: d.status,
                    ...priorityOf(d),
                    group_key: groupOf(d.course_code, d.priority_tier),
                };
            });
    }

    // Học phần chưa được đề xuất kỳ tới, kèm lý do bằng lời dễ hiểu do build_course_space ghi lại
    // (diễn đạt lại luật của bộ xét điều kiện, ví dụ "Chưa đạt học phần tiên quyết …").
    function excludedCourses(result, catalog) {
        return (result?.course_space?.decisions || [])
            .filter(d => d.status === 'ineligible')
            .map(d => {
                const info = catalog.get(d.course_code) || {};
                return {
                    code: d.course_code, name: info.course_name || d.course_code, credits: info.credits ?? '-',
                    reasons: [d.reason_text || 'Học phần chưa đủ điều kiện đăng ký ở học kỳ tới.'],
                    failed_rules: [String(d.reason_code || 'other').toLowerCase().replace(/^already_completed$/, 'already_passed')],
                    blocking_courses: d.blocking_courses || [],
                };
            });
    }

    // Engine priority recorded by build_course_space (null when absent).
    function priorityOf(decision) {
        if (!decision || typeof decision.priority_score !== 'number') {
            return { total_priority_score: null, priority_tier: null, priority_components: null };
        }
        return {
            total_priority_score: decision.priority_score,
            priority_tier: decision.priority_tier || null,
            priority_components: decision.priority_components || null,
        };
    }

    // Plain-language reason for one course, built only from course-level facts:
    // the explainer's ontology classification claim, the curriculum recommended
    // semester and the retake list.  Plan-level claims (validation, risk,
    // ranking) are shown once elsewhere instead of being repeated per course.
    // Lý do học lại: điểm các lần chưa đạt (từ lịch sử trong student_snapshot) và cách tính điểm tích lũy.
    function retakeSentence(code, failedAttempts) {
        const grades = (failedAttempts.get(code) || [])
            .map(a => (typeof a.grade === 'number' ? a.grade.toFixed(1) : null));
        const known = grades.filter(Boolean);
        const history = known.length
            ? `Lần học trước chưa đạt (điểm ${known.join(', ')})`
            : 'Lần học trước chưa đạt';
        return `${history}. Khi học lại, điểm tính vào điểm trung bình tích lũy là điểm cao nhất trong các lần học.`;
    }

    function courseReason(code, claims, recommendedSemester, nextSemester, retakeCodes, failedAttempts = new Map(), bridgeFor = null) {
        const cap = t => t.charAt(0).toUpperCase() + t.slice(1);
        const claim = claims.find(c => c.course_code === code && c.kind === 'course_classification');
        const kind = claim?.text.match(/là (học phần [^.]+)\.?$/);
        const badges = [];
        let first = kind ? cap(kind[1]) : (claim ? claim.text.replace(/\.$/, '') : '');
        if (bridgeFor) first = `Học phần điều kiện để học ${bridgeFor}`;
        if (first) badges.push(first);
        const isRetake = retakeCodes.has(code) || failedAttempts.has(code);
        if (isRetake) {
            first = first ? `${first}, cần học lại` : 'Cần học lại';
            badges.push('Học lại');
        }
        let second = '';
        if (bridgeFor) {
            second = 'Học phần này ngoài CTĐT, không tính vào tổng tín chỉ CTĐT.';
        } else if (recommendedSemester && nextSemester) {
            if (recommendedSemester === nextSemester) {
                first = first ? `${first}, đúng học kỳ khuyến nghị` : 'Đúng học kỳ khuyến nghị';
                badges.push('Đúng kỳ khuyến nghị');
            } else if (recommendedSemester < nextSemester) {
                second = `Chương trình xếp ở học kỳ ${recommendedSemester} nên cần ưu tiên hoàn thành sớm.`;
                badges.push(`Trễ so với học kỳ ${recommendedSemester}`);
            } else {
                second = `Chương trình xếp ở học kỳ ${recommendedSemester}, đây là học phần học trước.`;
                badges.push(`Học trước (học kỳ ${recommendedSemester})`);
            }
        }
        const text = [first ? `${first}.` : '', isRetake ? retakeSentence(code, failedAttempts) : '', second]
            .filter(Boolean).join(' ');
        return { reasons: badges, reason_text: text };
    }

    // Nhóm học phần dùng để xét thay thế: nhóm tự chọn của CTĐT; còn lại theo loại bắt buộc/ưu tiên.
    function makeGroupOf(result, decisionByCode) {
        const byCode = new Map();
        (result?.knowledge_context?.knowledge_snapshot?.elective_groups || []).forEach(g => {
            Object.keys(g.course_credits || {}).forEach(code => { if (!byCode.has(code)) byCode.set(code, g.group_id); });
        });
        return (code, tier) => {
            if (byCode.has(code)) return `group:${byCode.get(code)}`;
            const t = tier || decisionByCode.get(code)?.priority_tier || "other";
            return t.startsWith("mandatory") ? "mandatory" : `tier:${t}`;
        };
    }

    function adapt(result) {
        const candidates = indexBy(result?.candidates, 'plan_id');
        const catalog = indexBy(result?.knowledge_context?.catalog, 'course_code');
        const currentSemester = Number(result?.student_snapshot?.current_semester);
        const nextSemester = Number.isFinite(currentSemester) && currentSemester > 0 ? currentSemester + 1 : null;
        const scored = indexBy(result?.ranking?.scored_plans, 'plan_id');
        const explanations = indexBy(result?.explanations?.explanations, 'plan_id');
        const validation = indexBy(result?.validations, 'plan_id');
        const selected = result?.ranking?.selected_plans || [];
        const riskByHash = indexBy(result?.risk?.results, 'plan_hash');
        const retakeCodes = new Set((result?.risk?.results || []).flatMap(r => r.inputs?.retake_codes || []));
        const decisionByCode = indexBy(result?.course_space?.decisions, 'course_code');
        const groupOf = makeGroupOf(result, decisionByCode);
        // Bậc tiếng Anh ngoài CTĐT, học bổ sung để mở khóa một học phần của CTĐT.
        const bridges = indexBy(result?.knowledge_context?.knowledge_snapshot?.bridge_courses, 'course_code');
        const bridgeFor = code => {
            const target = bridges.get(code)?.target_course;
            return target ? `${catalog.get(target)?.course_name || target} (${target})` : null;
        };
        const passedCodes = new Set((result?.student_snapshot?.completed_courses || []));
        const failedAttempts = new Map();
        (result?.student_snapshot?.attempts || []).forEach(a => {
            if (a.outcome !== 'failed' || passedCodes.has(a.course_code)) return;
            failedAttempts.set(a.course_code, [...(failedAttempts.get(a.course_code) || []), a]);
        });
        const excluded = excludedCourses(result, catalog);
        return selected.map((selection, index) => {
            const candidate = candidates.get(selection.plan_id) || {};
            const score = scored.get(selection.plan_id) || {};
            const risk = riskByHash.get(score.plan_hash) || {};
            const explanation = explanations.get(selection.plan_id) || { claims: [] };
            const claims = explanation.claims || [];
            return {
                plan_id: selection.plan_id, plan_type: selection.strategy,
                plan_label: label[selection.strategy] || selection.strategy,
                risk_level: risk.risk_level || 'medium', risk_label: riskLabel[risk.risk_level] || 'Chưa rõ',
                rank_score: score.scores?.[selection.strategy] ?? 0,
                validation: validation.get(selection.plan_id),
                total_recommended_credits: (candidate.courses || []).reduce((sum, c) => sum + Number(c.credits || 0), 0),
                total_recommended_count: (candidate.courses || []).length,
                next_semester: nextSemester,
                risk_score: risk.risk_score ?? null,
                risk_components: risk.components || null,
                risk_inputs: risk.inputs || null,
                risk_version: risk.risk_version || null,
                target_credits: Number(result?.request?.target_credits) || null,
                credit_bounds: {
                    min: result?.knowledge_context?.policy_manifest?.credit_min ?? null,
                    max: result?.knowledge_context?.policy_manifest?.credit_max ?? null,
                },
                eligible_courses: eligibleCourses(result, catalog, new Set((candidate.courses || []).map(c => c.course_code)), groupOf, bridgeFor),
                excluded_courses: excluded,
                recommended_courses: (candidate.courses || []).map(course => ({
                    code: course.course_code, course_code: course.course_code,
                    recommended_semester: catalog.get(course.course_code)?.recommended_semester ?? null,
                    name: course.course_name || catalog.get(course.course_code)?.course_name || course.course_code,
                    course_name: course.course_name || catalog.get(course.course_code)?.course_name || course.course_code, credits: course.credits,
                    ...courseReason(course.course_code, claims, catalog.get(course.course_code)?.recommended_semester,
                        nextSemester, retakeCodes, failedAttempts, bridgeFor(course.course_code)),
                    bridge_for: bridgeFor(course.course_code),
                    ...priorityOf(decisionByCode.get(course.course_code)),
                    group_key: groupOf(course.course_code),
                })),
                agent_claims: claims, summary_metrics: { plan_name: label[selection.strategy] || selection.strategy },
            };
        });
    }
    return { adapt, label, riskLabel, ruleLabel };
})();
