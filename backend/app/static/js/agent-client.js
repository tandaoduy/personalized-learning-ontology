/* Persisted Agent Planning API client.  It deliberately keeps request and
 * feedback construction in one place so screens cannot invent stale hashes. */
window.AgentPlanning = (function () {
    const api = '/api/agent/runs';
    const id = (prefix) => `${prefix}-${Date.now()}-${crypto.randomUUID ? crypto.randomUUID() : Math.random().toString(36).slice(2)}`;

    async function request(url, options) {
        const response = await fetch(url, {
            ...options,
            headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
        });
        const body = await response.json().catch(() => ({}));
        if (!response.ok || !body.success) {
            const error = new Error(body.error || `AGENT_HTTP_${response.status}`);
            error.code = body.error;
            error.details = body.details;
            error.status = response.status;
            throw error;
        }
        return body.data;
    }

    function buildRequest({ studentId, goal = 'on_time', targetCredits = 15, preferredCourses = [], avoidedCourses = [] }) {
        return {
            request_id: id('request'), student_id: studentId, target_term_id: 'next-term',
            goal, target_credits: Number(targetCredits),
            preferred_courses: preferredCourses, avoided_courses: avoidedCourses,
        };
    }

    function resultHash(result) {
        // The server validates this against RankingResult's deterministic hash.
        // It is returned as ranking_hash on recent payloads and retained in state
        // artifacts on persisted runs; older payloads expose it in explanations.
        return result?.ranking_hash || result?.ranking?.ranking_hash ||
            result?.explanations?.ranking_hash || result?.state?.ranking_hash || null;
    }

    function feedback(result, { actorPseudonym, actorRole, action, selectedPlanId, operations = [], reason = '' }) {
        const displayedResultHash = resultHash(result);
        if (!displayedResultHash) throw new Error('AGENT_RESULT_HASH_MISSING');
        return {
            feedback_id: id('feedback'), run_id: result.run_id,
            displayed_result_hash: displayedResultHash, actor_pseudonym: actorPseudonym,
            actor_role: actorRole, action, selected_plan_id: selectedPlanId,
            operations, reason: reason || undefined, created_at: new Date().toISOString(),
        };
    }

    return {
        create: (input) => request(api, { method: 'POST', body: JSON.stringify(buildRequest(input)) }),
        replan: (result, input) => request(`${api}/${encodeURIComponent(result.run_id)}/replan`, {
            method: 'POST', body: JSON.stringify(feedback(result, { ...input, action: 'modify' })),
        }).then(data => data.result || result),
        confirm: (result, input) => request(`${api}/${encodeURIComponent(result.run_id)}/confirm`, {
            method: 'POST', body: JSON.stringify(feedback(result, { ...input, action: 'confirm' })),
        }).then(data => data.result || result),
        trace: (runId) => request(`${api}/${encodeURIComponent(runId)}/trace`, { method: 'GET' }),
        resultHash, buildRequest,
    };
})();
