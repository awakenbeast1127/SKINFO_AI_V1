from __future__ import annotations

from app.intelligence.contracts import (
    PROVIDER_CONTRACT_VERSION,
    BaselineDirectionCandidate,
    DirectionProposalOutput,
    DirectionProposalProvider,
    ProposedDirectionCandidate,
    StudentInputSnapshot,
    StudentUnderstandingProvider,
    UnderstandingProposal,
    baseline_candidate_from_catalog_item,
    snapshot_from_profile,
)
from app.intelligence.deterministic_providers import DeterministicUnderstandingProvider
from app.intelligence.orchestrator import (
    DiscoveryExecutionMode,
    UnderstandingResolution,
    resolve_student_profile,
)
from app.intelligence.profile_model import (
    PROFILE_SCHEMA_VERSION,
    AbilitySignal,
    ConditionalWillingnessSignal,
    ConstraintProfile,
    GoalSignal,
    InterestSignal,
    ProfileConflict,
    ProfileRevisionMeta,
    ProvenanceRef,
    RejectionSignal,
    StructuredStudentProfile,
)
from app.intelligence.projection import project_profile_to_scoring_signals
from app.intelligence.validation import (
    ProfileMergeResult,
    merge_understanding_proposals,
    verify_provenance_grounding,
)

__all__ = [
    "AbilitySignal",
    "BaselineDirectionCandidate",
    "ConditionalWillingnessSignal",
    "ConstraintProfile",
    "DeterministicUnderstandingProvider",
    "DirectionProposalOutput",
    "DirectionProposalProvider",
    "DiscoveryExecutionMode",
    "GoalSignal",
    "InterestSignal",
    "PROFILE_SCHEMA_VERSION",
    "PROVIDER_CONTRACT_VERSION",
    "ProfileConflict",
    "ProfileMergeResult",
    "ProfileRevisionMeta",
    "ProposedDirectionCandidate",
    "ProvenanceRef",
    "RejectionSignal",
    "StructuredStudentProfile",
    "StudentInputSnapshot",
    "StudentUnderstandingProvider",
    "UnderstandingProposal",
    "UnderstandingResolution",
    "baseline_candidate_from_catalog_item",
    "merge_understanding_proposals",
    "project_profile_to_scoring_signals",
    "resolve_student_profile",
    "snapshot_from_profile",
    "verify_provenance_grounding",
]
