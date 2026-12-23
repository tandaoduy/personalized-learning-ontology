"""WHY_PLAN: trả lời "Vì sao Agent đề xuất kế hoạch này?" từ lời giải thích đã được Agent sinh và lưu.

Công cụ KHÔNG tự suy ra lý do. Nó chỉ đọc `explanations` (GroundedExplanationBatch) trong kết quả của một lần chạy
Agent, kiểm tra tính toàn vẹn (lược đồ, băm xếp hạng, phiên bản ontology, kế hoạch tồn tại) rồi trả lại các claim
kèm `evidence_ids`/`source_refs`. Thiếu/không khớp bất kỳ thứ gì thì báo lỗi (fail-closed), không trả lời chay.
"""
from __future__ import annotations

from dataclasses import dataclass

from pydantic import ValidationError

from backend.app.schemas import GroundedClaim, GroundedExplanationBatch
from backend.app.schemas.ranking import RankingResult
from backend.app.services.grounded_explanation_service import ranking_hash
from backend.app.services.ontology_evidence_service import EvidenceSourceError

CLAIM_ORDER = {"course_classification": 0, "validation": 1, "risk": 2, "ranking": 3}


@dataclass(frozen=True)
class PlanExplanation:
    run_id: str
    plan_id: str
    is_recommended: bool
    strategy: str | None
    courses: tuple[tuple[str, float], ...]       # (mã học phần, số tín chỉ) của kế hoạch
    focus_course: str | None
    claims: tuple[GroundedClaim, ...]
    plan_hash: str
    validation_hash: str
    ranking_hash: str
    template_version: str
    knowledge_versions: dict
    other_plan_ids: tuple[str, ...]

    @property
    def evidence_ids(self) -> tuple[str, ...]:
        return tuple(sorted({e for claim in self.claims for e in claim.evidence_ids}))


def _fail(code: str):
    raise EvidenceSourceError(code)


def explain_plan(run_result: dict, expected_ontology_version: str, plan_id: str | None = None,
                 course_code: str | None = None) -> PlanExplanation:
    """`run_result`: dict do AgentRunStore.load_result/AgentPipeline trả về. `plan_id` mặc định = kế hoạch được đề xuất.

    `course_code`: chỉ lấy claim về học phần đó (vì sao có môn X trong kế hoạch)."""
    raw = run_result.get("explanations") if isinstance(run_result, dict) else None
    if not raw:
        _fail("WHY_PLAN_NO_EXPLANATIONS")
    try:
        batch = GroundedExplanationBatch.model_validate(raw)
    except ValidationError:
        _fail("WHY_PLAN_EXPLANATION_INVALID")
    ranking_raw = run_result.get("ranking")
    if not ranking_raw:
        _fail("WHY_PLAN_NO_RANKING")
    try:
        ranking = RankingResult.model_validate(ranking_raw)
    except ValidationError:
        _fail("WHY_PLAN_RANKING_INVALID")
    if ranking_hash(ranking) != batch.ranking_hash:      # lời giải thích thuộc một kết quả xếp hạng khác
        _fail("WHY_PLAN_RANKING_HASH_MISMATCH")

    chosen_id = plan_id or ranking.recommended_plan_id or (ranking.selected_plans[0].plan_id if ranking.selected_plans else None)
    if chosen_id is None:
        _fail("WHY_PLAN_NO_RECOMMENDED_PLAN")
    explanation = next((item for item in batch.explanations if item.plan_id == chosen_id), None)
    if explanation is None:
        _fail("WHY_PLAN_PLAN_NOT_EXPLAINED")
    if explanation.knowledge_versions.ontology_version != expected_ontology_version:
        _fail("WHY_PLAN_STALE_ONTOLOGY_VERSION")        # ontology đã đổi từ lúc Agent chạy: phải lập lại kế hoạch

    candidate = next((c for c in run_result.get("candidates") or [] if c.get("plan_id") == chosen_id), None)
    if candidate is None:
        _fail("WHY_PLAN_CANDIDATE_MISSING")
    courses = tuple((c["course_code"], float(c["credits"])) for c in candidate["courses"])

    claims = explanation.claims
    focus = None
    if course_code:
        focus = course_code.strip().upper()
        if focus not in {code for code, _ in courses}:
            _fail("WHY_PLAN_COURSE_NOT_IN_PLAN")
        claims = tuple(c for c in claims if c.course_code == focus)
        if not claims:
            _fail("WHY_PLAN_COURSE_CLAIM_MISSING")
    claims = tuple(sorted(claims, key=lambda c: (CLAIM_ORDER.get(c.kind, 9), c.claim_id)))
    strategy = next((s.strategy for s in ranking.selected_plans if s.plan_id == chosen_id), None)
    return PlanExplanation(
        run_id=str(run_result.get("run_id") or ""), plan_id=chosen_id,
        is_recommended=(chosen_id == ranking.recommended_plan_id), strategy=strategy, courses=courses,
        focus_course=focus, claims=claims, plan_hash=explanation.plan_hash,
        validation_hash=explanation.validation_hash, ranking_hash=explanation.ranking_hash,
        template_version=explanation.template_version,
        knowledge_versions=explanation.knowledge_versions.model_dump(mode="json"),
        other_plan_ids=tuple(sorted(i.plan_id for i in batch.explanations if i.plan_id != chosen_id)))
