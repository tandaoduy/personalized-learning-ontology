"""Public schema contracts for planning capabilities (Pydantic v2)."""
from .common import KnowledgeVersion
from .snapshot import CourseAttemptSnapshot, StudentSnapshot, KnowledgeSnapshot, PriorStudyRequirement, ElectiveQuota, ElectiveGroupPolicy, PolicySource, SourceManifest
from .planning import PlanningRequest, CandidateCourse, CandidatePlan
from .evidence import RDFTriple, QueryBinding, EvidenceRecord, OntologyFactEvidence
from .validation import ValidationIssue, ValidationResult
from .capability import ToolCallContext, ToolError, Provenance, ToolResult
from .feedback import AdjustmentRequest, ConfirmationResult, FeedbackNormalization, FeedbackOperation, FeedbackReceipt, FeedbackRequest
from .agent_state import AgentState, ToolTraceEvent, ValidationSummary
from .ranking import (
    RankingContext, RiskComponents, RiskInputs, RiskResult, RiskBatch,
    NormalizationRange, ScoredPlan, SelectedPlan, PairwiseDiversity,
    SelectionDecision, RankingResult,
)
from .explanation import GroundedClaim, GroundedExplanation, GroundedExplanationBatch
from .capability_output import (
    StudentContextOutput, KnowledgeContext, PolicyManifest, CourseInfo,
    CourseSpace, EligibilityDecision, GenerationResult, GenerationAttemptRecord, ValidatedPlan
)

__all__ = [
    "PriorStudyRequirement", "ElectiveQuota", "ElectiveGroupPolicy", "PolicySource", "SourceManifest", "KnowledgeVersion", "CourseAttemptSnapshot", "StudentSnapshot", "KnowledgeSnapshot",
    "PlanningRequest", "CandidateCourse", "CandidatePlan", "RDFTriple", "QueryBinding",
    "EvidenceRecord", "OntologyFactEvidence", "ValidationIssue", "ValidationResult",
    "ToolCallContext", "ToolError", "Provenance", "ToolResult", "AgentState",
    "ToolTraceEvent", "ValidationSummary", "FeedbackOperation", "FeedbackRequest",
    "AdjustmentRequest", "ConfirmationResult", "FeedbackNormalization", "FeedbackReceipt",
    "StudentContextOutput", "KnowledgeContext", "PolicyManifest", "CourseInfo",
    "CourseSpace", "EligibilityDecision", "GenerationResult", "GenerationAttemptRecord", "ValidatedPlan",
    "RankingContext", "RiskComponents", "RiskInputs", "RiskResult", "RiskBatch",
    "NormalizationRange", "ScoredPlan", "SelectedPlan", "PairwiseDiversity",
    "SelectionDecision", "RankingResult",
    "GroundedClaim", "GroundedExplanation", "GroundedExplanationBatch",
]
