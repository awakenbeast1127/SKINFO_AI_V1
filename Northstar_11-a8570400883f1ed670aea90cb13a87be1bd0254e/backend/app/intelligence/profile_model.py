from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

PROFILE_SCHEMA_VERSION: Literal["1.0"] = "1.0"

SourceFieldName = Literal[
    "interests",
    "customInterests",
    "discoveryPrompt",
    "industries",
    "activities",
    "technicalSkills",
    "softSkills",
    "projects",
    "achievements",
    "goalTypes",
    "goalOther",
    "shortTermGoals",
    "longTermGoals",
    "weeklyHours",
    "equipment",
    "budget",
    "limitations",
]

FactSourceType = Literal[
    "explicit_user",
    "inferred_deterministic",
    "inferred_llm",
    "reflection_feedback",
]

ConfirmationState = Literal["student_confirmed", "system_inferred", "disputed"]
ConfidenceLevel = Literal["high", "medium", "low"]
RejectionScope = Literal["field", "activity"]
RejectionStrength = Literal["explicit_rejection", "soft_dislike"]
GoalKind = Literal["generic_aspiration", "domain_specific_goal"]
GoalHorizon = Literal["short_term", "long_term", "unspecified"]
AbilityEvidenceLevel = Literal["self_reported_skill", "project_demonstrated", "beginner_gap"]
WillingnessIntentKind = Literal["beginner_learning_intent", "qualified_interest", "uncertain"]
ConflictKind = Literal[
    "explicit_interest_vs_rejection",
    "written_goal_vs_rejection",
    "positive_vs_negative_notes",
    "reflection_vs_profile",
]


class ProvenanceRef(BaseModel):
    """Verifiable link from a structured profile fact back to a cited student input field.

    Note: Verifying that evidence_excerpt and optional offsets belong to the cited
    source_field establishes evidence authenticity only — not semantic truth or
    correctness of an interpretation.
    """

    model_config = ConfigDict(extra="forbid")

    source_field: SourceFieldName
    source_type: FactSourceType
    evidence_excerpt: str = Field(default="", max_length=240)
    span_start: int | None = Field(default=None, ge=0)
    span_end: int | None = Field(default=None, ge=0)
    matched_evidence: list[str] = Field(default_factory=list, max_length=6)


class InterestSignal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    topic: str = Field(min_length=1, max_length=100)
    canonical_theme: str | None = Field(default=None, max_length=100)
    confirmation: ConfirmationState
    confidence: ConfidenceLevel | None = None
    provenance: list[ProvenanceRef] = Field(min_length=1, max_length=6)


class RejectionSignal(BaseModel):
    """Explicit rejection or soft dislike with explicit field vs. activity scope.

    M4.2 preserves scope='activity' in the profile contract without claiming
    activity-level scoring enforcement before catalog activityFacets exist (M6).
    """

    model_config = ConfigDict(extra="forbid")

    target: str = Field(min_length=1, max_length=100)
    canonical_theme: str | None = Field(default=None, max_length=100)
    scope: RejectionScope
    strength: RejectionStrength = "explicit_rejection"
    provenance: list[ProvenanceRef] = Field(min_length=1, max_length=6)


class ConditionalWillingnessSignal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    topic: str = Field(min_length=1, max_length=100)
    canonical_theme: str | None = Field(default=None, max_length=100)
    condition: str = Field(min_length=1, max_length=200)
    intent_kind: WillingnessIntentKind
    provenance: list[ProvenanceRef] = Field(min_length=1, max_length=6)


class GoalSignal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1, max_length=200)
    kind: GoalKind
    horizon: GoalHorizon = "unspecified"
    canonical_theme: str | None = Field(default=None, max_length=100)
    provenance: list[ProvenanceRef] = Field(min_length=1, max_length=6)


class AbilitySignal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    skill: str = Field(min_length=1, max_length=100)
    evidence_level: AbilityEvidenceLevel
    provenance: list[ProvenanceRef] = Field(min_length=1, max_length=4)


class ConstraintProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    weekly_hours: int | None = Field(default=None, ge=1, le=168)
    equipment: Literal["", "full", "limited", "phone", "none"] = ""
    budget: Literal["", "none", "some", "tight"] = ""
    limitations: str = Field(default="", max_length=1000)


class ProfileConflict(BaseModel):
    model_config = ConfigDict(extra="forbid")

    conflict_id: str = Field(min_length=1, max_length=80)
    kind: ConflictKind
    topic: str = Field(min_length=1, max_length=100)
    summary: str = Field(min_length=1, max_length=280)
    clarification_question: str = Field(min_length=1, max_length=240)
    provenance: list[ProvenanceRef] = Field(default_factory=list, max_length=6)


class ProfileRevisionMeta(BaseModel):
    """Lightweight stateless version header (no event sourcing or DB in M4.2)."""

    model_config = ConfigDict(extra="forbid")

    revision_id: str = Field(min_length=1, max_length=64)
    base_schema_version: Literal["1.0"] = PROFILE_SCHEMA_VERSION
    created_at: str = Field(min_length=1, max_length=40)
    provider_sources: list[str] = Field(default_factory=list, max_length=8)
    has_pending_conflicts: bool = False


class StructuredStudentProfile(BaseModel):
    """Authoritative Layer 3 student profile constructed exclusively by Layer 4."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0"] = PROFILE_SCHEMA_VERSION
    revision: ProfileRevisionMeta
    explicit_interests: list[InterestSignal] = Field(default_factory=list, max_length=30)
    inferred_interests: list[InterestSignal] = Field(default_factory=list, max_length=16)
    rejections: list[RejectionSignal] = Field(default_factory=list, max_length=16)
    conditional_willingness: list[ConditionalWillingnessSignal] = Field(
        default_factory=list, max_length=16
    )
    goals: list[GoalSignal] = Field(default_factory=list, max_length=20)
    abilities: list[AbilitySignal] = Field(default_factory=list, max_length=40)
    constraints: ConstraintProfile = Field(default_factory=ConstraintProfile)
    conflicts: list[ProfileConflict] = Field(default_factory=list, max_length=10)
    positive_text_by_field: dict[str, str] = Field(default_factory=dict)
