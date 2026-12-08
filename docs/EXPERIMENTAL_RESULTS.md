# Experimental Results

This document is generated from frozen experiment artifacts by `scripts/build_results_summary.py`. It is a paper-ready Results draft, not a claim that proxy academic policies are official NTU regulations.

## Experimental setting

All baseline and ontology-component ablation runs use 364 pseudonymised profiles, `target_term_id=next-term`, target-credit cap 18, common search budget, and seeds 41–50 for stochastic methods. The no-ontology agent artifact is the controlled rerun used by Stage 6. E2E and confirmation results are reported separately because they evaluate contracts and transaction safety, not comparative recommendation quality.

## Metric interpretation

`Internal Generation Yield` is emitted candidates divided by all internal generation attempts. `Emitted Candidate Validity` is validator-valid emitted candidates divided by candidates emitted for validation. The two quantities must not be merged because duplicate/empty/rejected internal search attempts do not reach validation.

`Final Recommendation Coverage` is the proportion of requests for which at least one validator-valid plan is available. None of these metrics is system accuracy.

## Baseline comparison

| Method | Internal Generation Yield | Emitted Candidate Validity | Final Recommendation Coverage | No-plan Rate | Mean latency (s) |
|---|---:|---:|---:|---:|---:|
| BL-01 Rule-based | 100.00% | 91.48% | 91.48% | 8.52% | 1.204 |
| BL-02 Greedy | 100.00% | 91.48% | 91.48% | 8.52% | 0.892 |
| BL-03 Beam Search | 100.00% +/- 0.00% | 91.48% +/- 0.00% | 91.48% +/- 0.00% | 8.52% | 0.906 |
| BL-04 Agent without Ontology Guidance + Full Validator | 100.00% +/- 0.00% | 0.38% +/- 0.14% | 1.13% +/- 0.42% | 98.87% | 3.482 |
| BL-05 Agent có Ontology | 67.80% +/- 9.74% | 92.75% +/- 0.34% | 91.48% +/- 0.00% | 8.52% | 0.905 |

![Emitted Candidate Validity by baseline](assets/results-baseline-emitted-candidate-validity.svg)

All final recommendations are validator-gated. Therefore, the central ontology comparison is BL-04 versus BL-05, reported with the three harmonised metrics after both experiments are rerun. The BL-05 baseline and `full_ontology` ablation are distinct experimental pipelines and must be reported in their own tables, never pooled as one observation. Do not reuse pre-v5 values because their denominators or validator-error accounting are not comparable with the frozen protocol.

## RQ1 — Ontology component ablation

| Generator configuration | Internal Generation Yield | Emitted Candidate Validity | Final Recommendation Coverage | Change from full | Violations of removed rule |
|---|---:|---:|---:|---:|---:|
| Ontology đầy đủ | 67.80% +/- 9.74% | 92.75% +/- 0.34% | 91.48% +/- 0.00% | +0.00 pp | 0 |
| Bỏ tiên quyết | 59.65% +/- 7.08% | 34.80% +/- 3.77% | 33.79% +/- 0.29% | -57.95 pp | 10179 |
| Bỏ song hành | 64.62% +/- 7.42% | 87.73% +/- 0.38% | 86.81% +/- 0.00% | -5.02 pp | 381 |
| Bỏ quan hệ CTĐT | 82.34% +/- 5.27% | 49.33% +/- 3.31% | 60.03% +/- 1.44% | -43.42 pp | 12492 |
| Bỏ kỳ mở | 69.93% +/- 8.53% | 55.90% +/- 2.37% | 60.33% +/- 0.60% | -36.85 pp | 4736 |
| Bỏ quota tự chọn | 80.19% +/- 5.98% | 40.25% +/- 4.42% | 51.37% +/- 1.43% | -52.50 pp | 21111 |

![Ontology component ablation](assets/results-ontology-ablation.svg)

The full ontology evaluator remains active in every ablation; therefore the table measures the contribution of each relation family to **generating valid candidates**, rather than weakening the evaluator. Numerical claims must be regenerated under the harmonised metric contract.

## End-to-end contract evidence

The frozen E2E matrix reports 11/11 passed contracts, 27/33 Candidate Attempt Validity (81.82%), 11/11 negative probes, 9/9 applicable re-planning cases, and 100.00% average evidence coverage. These results establish integration/contract coverage only; they do not establish superiority over baselines or completeness of institutional policies.

## Controlled Agentic Re-planning

A controlled re-planning experiment evaluated 100 pseudonymised, feedback-ready profiles. Each profile received one deterministic advisor-style adjustment: exclude a displayed course, require an eligible course, reduce the target credit load, or change the goal from `on_time` to `accelerated`. A successful result had to satisfy the normalized adjustment and pass the full `StandardValidator`.

| Condition | Valid and feedback-satisfied | Retained hard constraints | Mean re-planning rounds (successes) | Mean latency (s) | Mean evidence coverage |
|---|---:|---:|---:|---:|---:|
| Stateful re-planning | 64/100 (64.00%) | 64/100 (64.00%) | 1.00 | 0.590 | 100.00% |
| Stateless re-run | 64/100 (64.00%) | 64/100 (64.00%) | 1.00 | 0.574 | 100.00% |

The paired outcomes were 64 both-success, 0 stateful-only success, 0 stateless-only success, and 36 both-failed. This one-turn deterministic protocol verifies feedback normalization, revalidation, evidence linkage, and state lineage, but does **not** show an efficiency or success-rate advantage of retained state.

## External prerequisite portability — UIUC

The public UIUC prerequisite CSV was mapped to the project's `Course`, `courseCode`, and `hasPrerequisiteCourse` RDF vocabulary. The mapping contained 8,589 source course rows and 6,158 prerequisite relations, with 0 relation mismatches after RDF round-trip checking.

For 100 sampled UIUC courses, paired synthetic student states represented all declared prerequisites completed versus one prerequisite missing. The RDF validator agreed with the source CSV on 200/200 states (100.00%); it accepted 100/100 valid states and rejected 100/100 invalid states.

This is a prerequisite-only portability experiment. It does not model UIUC curriculum, credits, offering, quota, calendar, or institutional policy, and must not be treated as an audit of either UIUC or NTU policy.


## Confirmation and freshness experiment

The confirmation experiment contains 20 feedback-ready, pseudonymised profiles: 12 unchanged-source confirmations, 4 student-snapshot stale probes, and 4 knowledge-snapshot stale probes. The runner replaced two non-feedback-ready profiles during deterministic selection.

| Metric | Result |
|---|---:|
| Confirmation Success Rate (unchanged source) | 100.00% |
| Final Validation Pass Rate (unchanged source) | 100.00% |
| Stale Detection Rate | 100.00% |
| Unsafe Confirmation Rate | 0.00% |
| Refresh Lineage Rate | 100.00% |
| Feedback-ready coverage while sampling | 90.91% |

No stale probe was committed as confirmed. This supports transaction freshness of the human-in-the-loop confirmation workflow; it is not a human acceptance study.

Baseline and ablation have different frozen source revisions; report their tables separately and rerun the ablation at the baseline revision before making a paired comparative claim.

## Scope and limitations

- Curriculum, prerequisite/corequisite, quota, offering and calendar sources remain provisional/proxy/unavailable until mapped to versioned official NTU documents.
- Human evaluation has not yet been conducted; Advisor Agreement, Acceptance Rate, Edit Distance, NDCG@3/MRR, usefulness and trust must not be reported as measured results.

## Artifact provenance

- Baselines: `artifacts\stage6_baselines\20261018T084636Z`.
- Ablation: `artifacts\ontology_ablation\20261016T235757772618Z`.
- Baseline provenance: `0b7a67364a6de3eaebc40559123a392b23eec3eb` / tree `1ca61b9fc4310072f9d80b87cd9d45739d111335`.
- Ablation provenance: `c454a6eb8b0c94ac091e7585a1ff0c3bedcd1eb2` / tree `63fec80049a975d74c4ab9f6e23b12e349f48724`.
- E2E: `artifacts/e2e_scenarios/20260916T115000Z`.
- Confirmation: `artifacts/confirmation_experiment/20261006T034141939726Z`.
- Agentic re-planning: `artifacts\agentic_replanning\20261031T090806198468Z`.
- UIUC external validation: `artifacts\uiuc_external_validation\20261031T123904Z`.
