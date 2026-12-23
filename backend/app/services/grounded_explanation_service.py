"""Build Vietnamese explanations only from Validator, Risk and Ranking evidence."""
from hashlib import sha256
import json

from backend.app.schemas import (
    GroundedClaim, GroundedExplanation, GroundedExplanationBatch,
    RankingResult, RiskBatch, ValidatedPlan,
)

TEMPLATE_VERSION = "grounded-explanation-vi-v3"
# Lời giải thích dành cho sinh viên: nói mức rủi ro và loại phương án bằng chữ, không in điểm số hay mã chiến lược.
RISK_VI = {"low": "thấp", "medium": "trung bình", "high": "cao"}
STRATEGY_VI = {"safe": "an toàn", "balanced": "cân bằng", "accelerated": "học vượt"}
# Theo trọng số xếp hạng trong knowledge/rules/ranking_pdf3_v1.json (safe: độ an toàn cao nhất; accelerated: mở khóa).
STRATEGY_GOAL_VI = {"safe": "ưu tiên rủi ro thấp và các môn bắt buộc",
                    "balanced": "cân bằng giữa môn bắt buộc, số tín chỉ mục tiêu và khối lượng học",
                    "accelerated": "ưu tiên các môn mở đường cho nhiều môn phía sau để học nhanh hơn"}


def ranking_hash(ranking: RankingResult) -> str:
    """Stable result identity across API JSON serialization and process restart."""
    payload = json.dumps(ranking.model_dump(mode="json"), sort_keys=True,
                         separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + sha256(payload.encode("utf-8")).hexdigest()


def _program_classification(record) -> str | None:
    """Phân loại theo khung CTĐT riêng, lấy từ bằng chứng curriculum_membership mà Validator đã ghi."""
    if record is None or record.result != "pass":
        return None
    inputs = {binding.variable: binding.value for binding in record.rule_inputs}
    program_id = json.loads(inputs.get("program_id") or "null")
    if not program_id:
        return None
    bridge_target = json.loads(inputs.get("bridge_target") or "null")
    if bridge_target:
        return f"Học phần điều kiện (ngoài CTĐT) để học {bridge_target}, không tính vào tổng tín chỉ CTĐT"
    if json.loads(inputs.get("program_elective_group") or "null"):
        return "Học phần tự chọn theo CTĐT"
    return "Học phần bắt buộc theo CTĐT"


def _category(label: str) -> str:
    """Loại học phần suy từ chính nhãn phân loại ở trên (không suy từ tên môn)."""
    lowered = label.lower()
    if lowered.startswith("học phần điều kiện"):
        return "bridge"
    return "elective" if "tự chọn" in lowered else "required"


def _classification(fact) -> str:
    if fact.is_required_specialization:
        return "Học phần bắt buộc chuyên ngành"
    if fact.is_elective_specialization:
        return "Học phần tự chọn chuyên ngành"
    if fact.is_required_major:
        return "Học phần bắt buộc ngành"
    if fact.is_elective_major:
        return "Học phần tự chọn ngành"
    raise ValueError("COURSE_CLASSIFICATION_EVIDENCE_MISSING")


def build_grounded_explanations(plans: tuple[ValidatedPlan, ...], risks: RiskBatch,
                                ranking: RankingResult) -> GroundedExplanationBatch:
    """Return claims whose factual content is linked to ontology/rule evidence.

    This service never infers a course category from its name, score or
    specialization membership alone.
    """
    if not plans or not ranking.selected_plans:
        raise ValueError("EXPLANATION_INPUT_EMPTY")
    rank_hash = ranking_hash(ranking)
    plan_by_id = {item.candidate.plan_id: item for item in plans}
    risk_by_hash = {item.plan_hash: item for item in risks.results}
    score_by_id = {item.plan_id: item for item in ranking.scored_plans}
    strategy_by_id = {item.plan_id: item.strategy for item in ranking.selected_plans}
    if set(strategy_by_id) - set(plan_by_id) or set(strategy_by_id) - set(score_by_id):
        raise ValueError("EXPLANATION_PLAN_MISMATCH")

    output = []
    for plan_id in sorted(strategy_by_id):
        plan = plan_by_id[plan_id]
        validation = plan.validation
        if validation.status != "valid":
            raise ValueError("EXPLANATION_REQUIRES_VALID_PLAN")
        risk = risk_by_hash.get(plan.candidate_hash)
        if risk is None or risk.validation_hash != plan.validation_hash:
            raise ValueError("EXPLANATION_RISK_MISMATCH")
        scored = score_by_id[plan_id]
        facts = {fact.course_code: fact for fact in validation.ontology_evidence if fact.query_id == "Q_CATEGORY_01"}
        membership = {record.course_code: record for record in validation.evidence if record.rule_id == "curriculum_membership"}
        claims = []
        for course in plan.candidate.courses:
            fact = facts.get(course.course_code)
            if fact is None:
                raise ValueError("COURSE_CLASSIFICATION_EVIDENCE_MISSING")
            record = membership.get(course.course_code)
            # Sinh viên theo CTĐT riêng: phân loại theo khung CTĐT đó (dẫn chứng thêm bằng bản ghi
            # curriculum_membership của Validator); khung chung: phân loại ngành/chuyên ngành trong ontology.
            program_label = _program_classification(record)
            label = program_label or _classification(fact)
            evidence_ids = (fact.evidence_id,) + ((record.evidence_id,) if program_label else ())
            claims.append(GroundedClaim(
                claim_id=f"claim-{plan_id}-{course.course_code}-classification",
                kind="course_classification",
                text=f"{course.course_code} ({course.credits:g} tín chỉ) là {label[:1].lower() + label[1:]}.",
                decision_ids=(f"classification:{course.course_code}",),
                evidence_ids=evidence_ids, source_refs=(fact.source_ref,), course_code=course.course_code,
                category=_category(label), category_label=label,
            ))
        validation_ids = tuple(record.evidence_id for record in validation.evidence if record.rule_id == "credit_limit")
        if not validation_ids:
            raise ValueError("VALIDATION_EVIDENCE_MISSING")
        claims.append(GroundedClaim(
            claim_id=f"claim-{plan_id}-validation", kind="validation",
            text=("Phương án đã được kiểm tra và đáp ứng mọi điều kiện đăng ký: đủ môn tiên quyết, học cùng môn song hành, "
                  "môn có mở lớp ở học kỳ tới và tổng tín chỉ nằm trong giới hạn cho phép."),
            decision_ids=(f"validation:{plan_id}:valid",), evidence_ids=validation_ids,
            source_refs=tuple(sorted({record.source_ref for record in validation.evidence if record.rule_id == "credit_limit"})),
        ))
        claims.append(GroundedClaim(
            claim_id=f"claim-{plan_id}-risk", kind="risk",
            text=f"Mức rủi ro của phương án là {RISK_VI.get(risk.risk_level, risk.risk_level)} "
                 "(tính theo khối lượng tín chỉ, số môn học lại và kết quả học tập hiện tại).",
            decision_ids=(f"risk:{plan.candidate_hash}",), evidence_ids=validation_ids,
            source_refs=risk.source_refs,
        ))
        strategy = strategy_by_id[plan_id]
        claims.append(GroundedClaim(
            claim_id=f"claim-{plan_id}-ranking", kind="ranking",
            text=f"Đây là phương án {STRATEGY_VI.get(strategy, strategy)} tốt nhất trong các phương án hợp lệ, "
                 f"{STRATEGY_GOAL_VI.get(strategy, 'theo mục tiêu đã chọn')}.",
            decision_ids=(f"ranking:{plan_id}:{strategy}",), evidence_ids=validation_ids,
            source_refs=tuple(sorted(set(scored.source_refs))),
        ))
        output.append(GroundedExplanation(
            plan_id=plan_id, plan_hash=plan.candidate_hash, validation_hash=plan.validation_hash,
            ranking_hash=rank_hash, knowledge_versions=plan.candidate.knowledge_versions,
            template_version=TEMPLATE_VERSION, claims=tuple(claims),
        ))
    return GroundedExplanationBatch(ranking_hash=rank_hash, explanations=tuple(output))
