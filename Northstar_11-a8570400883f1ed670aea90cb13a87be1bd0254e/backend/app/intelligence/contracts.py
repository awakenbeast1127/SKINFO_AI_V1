from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

from app.catalog import DirectionCatalogItem, ResourceProfile
from app.intelligence.profile_model import (
    AbilitySignal,
    ConditionalWillingnessSignal,
    GoalSignal,
    InterestSignal,
    ProfileConflict,
    ProvenanceRef,
    RejectionSignal,
    SourceFieldName,
    StructuredStudentProfile,
)
from app.scoring import _as_list, _normalise, _parse_weekly_hours

PROVIDER_CONTRACT_VERSION: Literal["1.0"] = "1.0"


@dataclass(frozen=True)
class StudentInputSnapshot:
    """Allowlisted, immutable student input DTO passed to Layer 2 providers.

    Contains strictly domain data — never httpx.AsyncClient, FastAPI Request,
    Settings, or API credentials.
    """

    interests: tuple[str, ...] = ()
    custom_interests: tuple[str, ...] = ()
    discovery_prompt: str = ""
    industries: str = ""
    activities: str = ""
    technical_skills: tuple[str, ...] = ()
    soft_skills: tuple[str, ...] = ()
    projects: tuple[str, ...] = ()
    achievements: tuple[str, ...] = ()
    goal_types: tuple[str, ...] = ()
    goal_other: str = ""
    short_term_goals: str = ""
    long_term_goals: str = ""
    weekly_hours: int | None = None
    equipment: str = ""
    budget: str = ""
    limitations: str = ""
    # Preserve original raw string/list values for exact provenance verification on list-like text inputs
    raw_technical_skills: str | tuple[str, ...] = ()
    raw_soft_skills: str | tuple[str, ...] = ()
    raw_projects: str | tuple[str, ...] = ()
    raw_achievements: str | tuple[str, ...] = ()

    def get_source_field_value(self, field_name: SourceFieldName) -> str | tuple[str, ...]:
        """Return the raw text or tuple of strings corresponding to a SourceFieldName."""
        mapping: dict[SourceFieldName, str | tuple[str, ...]] = {
            "interests": self.interests,
            "customInterests": self.custom_interests,
            "discoveryPrompt": self.discovery_prompt,
            "industries": self.industries,
            "activities": self.activities,
            "technicalSkills": self.raw_technical_skills
            if isinstance(self.raw_technical_skills, str)
            else self.technical_skills,
            "softSkills": self.raw_soft_skills
            if isinstance(self.raw_soft_skills, str)
            else self.soft_skills,
            "projects": self.raw_projects
            if isinstance(self.raw_projects, str)
            else self.projects,
            "achievements": self.raw_achievements
            if isinstance(self.raw_achievements, str)
            else self.achievements,
            "goalTypes": self.goal_types,
            "goalOther": self.goal_other,
            "shortTermGoals": self.short_term_goals,
            "longTermGoals": self.long_term_goals,
            "weeklyHours": str(self.weekly_hours) if self.weekly_hours is not None else "",
            "equipment": self.equipment,
            "budget": self.budget,
            "limitations": self.limitations,
        }
        return mapping[field_name]


def _preserve_raw_skill_field(value: Any) -> str | tuple[str, ...]:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (list, tuple)):
        return tuple(str(x).strip() for x in value if str(x).strip())
    return ()


def snapshot_from_profile(profile: Any) -> StudentInputSnapshot:
    """Build an allowlisted StudentInputSnapshot from a ProfilePayload or dict."""
    data = profile.model_dump() if hasattr(profile, "model_dump") else (profile or {})
    return StudentInputSnapshot(
        interests=tuple(_as_list(data.get("interests"))),
        custom_interests=tuple(_as_list(data.get("customInterests"))),
        discovery_prompt=str(data.get("discoveryPrompt") or "").strip(),
        industries=str(data.get("industries") or "").strip(),
        activities=str(data.get("activities") or "").strip(),
        technical_skills=tuple(_as_list(data.get("technicalSkills"))),
        soft_skills=tuple(_as_list(data.get("softSkills"))),
        projects=tuple(_as_list(data.get("projects"))),
        achievements=tuple(_as_list(data.get("achievements"))),
        goal_types=tuple(_as_list(data.get("goalTypes"))),
        goal_other=str(data.get("goalOther") or "").strip(),
        short_term_goals=str(data.get("shortTermGoals") or "").strip(),
        long_term_goals=str(data.get("longTermGoals") or "").strip(),
        weekly_hours=_parse_weekly_hours(data.get("weeklyHours")),
        equipment=_normalise(data.get("equipment")),
        budget=_normalise(data.get("budget")),
        limitations=str(data.get("limitations") or "").strip(),
        raw_technical_skills=_preserve_raw_skill_field(data.get("technicalSkills")),
        raw_soft_skills=_preserve_raw_skill_field(data.get("softSkills")),
        raw_projects=_preserve_raw_skill_field(data.get("projects")),
        raw_achievements=_preserve_raw_skill_field(data.get("achievements")),
    )


class UnderstandingProposal(BaseModel):
    """Proposed-facts delta returned by any StudentUnderstandingProvider.

    Providers NEVER return or overwrite a complete StructuredStudentProfile.
    Layer 4 deterministically validates, grounds, and merges this delta with
    student-confirmed explicit facts.
    """

    model_config = ConfigDict(extra="forbid")

    contract_version: Literal["1.0"] = PROVIDER_CONTRACT_VERSION
    provider_name: str = Field(min_length=1, max_length=64)
    proposed_inferred_interests: list[InterestSignal] = Field(default_factory=list, max_length=16)
    proposed_rejections: list[RejectionSignal] = Field(default_factory=list, max_length=16)
    proposed_conditional_willingness: list[ConditionalWillingnessSignal] = Field(
        default_factory=list, max_length=16
    )
    proposed_written_goals: list[GoalSignal] = Field(default_factory=list, max_length=12)
    proposed_ability_cues: list[AbilitySignal] = Field(default_factory=list, max_length=20)
    proposed_conflicts: list[ProfileConflict] = Field(default_factory=list, max_length=10)
    positive_text_by_field: dict[str, str] | None = None


@runtime_checkable
class StudentUnderstandingProvider(Protocol):
    """Layer 2 protocol: interprets StudentInputSnapshot into a proposed-facts delta.

    Independent of any external intelligence engine's internal package structure;
    any future engine integrates via an adapter returning UnderstandingProposal.
    """

    name: str
    contract_version: str

    async def understand(
        self,
        snapshot: StudentInputSnapshot,
    ) -> UnderstandingProposal: ...


class BaselineDirectionCandidate(BaseModel):
    """Typed, immutable read-only view of a curated catalog candidate."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(min_length=1, max_length=100)
    domainCluster: str = Field(min_length=1, max_length=100)
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=2000)
    interestTags: tuple[str, ...] = Field(min_length=1)
    goalTags: tuple[str, ...] = Field(min_length=1)
    skills: tuple[str, ...] = Field(min_length=1)
    resourceProfile: ResourceProfile
    origin: Literal["curated_baseline"] = "curated_baseline"


def baseline_candidate_from_catalog_item(
    item: DirectionCatalogItem | dict[str, Any],
) -> BaselineDirectionCandidate:
    """Convert a validated DirectionCatalogItem or catalog dict into a typed read-only candidate."""
    data = item.model_dump() if isinstance(item, DirectionCatalogItem) else item
    rp = data.get("resourceProfile")
    resource_profile = (
        rp if isinstance(rp, ResourceProfile) else ResourceProfile.model_validate(rp or {})
    )
    return BaselineDirectionCandidate(
        id=str(data["id"]),
        domainCluster=str(data["domainCluster"]),
        title=str(data["title"]),
        description=str(data["description"]),
        interestTags=tuple(str(x) for x in data["interestTags"]),
        goalTags=tuple(str(x) for x in data["goalTags"]),
        skills=tuple(str(x) for x in data["skills"]),
        resourceProfile=resource_profile,
        origin="curated_baseline",
    )


class ProposedDirectionCandidate(BaseModel):
    """Future-compatible bounded schema for M6+ dynamic direction proposals.

    Contract-only in M4.2 — dynamic candidate generation is NOT executed at runtime.
    Before M6 activation, candidate ingestion must additionally enforce:
    1. Candidate provenance and origin tagging (origin='llm_proposed' + verified ProvenanceRef).
    2. Semantic deduplication against curated baseline candidates (beyond slug ID collisions).
    3. Canonical domainCluster and primary interestTags[0] taxonomy validation.
    4. Deterministic scoring compatibility (provider scores ignored; scored via scoring.py).
    5. Ranking fairness and profile-level denominator invariance across curated and proposed items.
    """

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=3, max_length=80, pattern=r"^[a-z0-9-]+$")
    domainCluster: str = Field(min_length=2, max_length=60)
    title: str = Field(min_length=3, max_length=140)
    description: str = Field(min_length=20, max_length=600)
    whyExplore: str = Field(min_length=20, max_length=500)
    skills: list[str] = Field(min_length=2, max_length=8)
    paths: list[str] = Field(min_length=1, max_length=6)
    experiment: str = Field(min_length=20, max_length=500)
    interestTags: list[str] = Field(min_length=1, max_length=4)
    activityFacets: list[str] = Field(default_factory=list, max_length=6)
    goalTags: list[str] = Field(min_length=1, max_length=4)
    learningPotential: str = Field(min_length=10, max_length=300)
    practicalAccessibility: str = Field(min_length=10, max_length=300)
    resourceProfile: ResourceProfile
    nextExplorationSteps: list[str] = Field(min_length=1, max_length=5)
    uncertainties: list[str] = Field(min_length=1, max_length=6)
    origin: Literal["llm_proposed"] = "llm_proposed"
    provenance: list[ProvenanceRef] = Field(min_length=1, max_length=6)


class DirectionProposalOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    contract_version: Literal["1.0"] = PROVIDER_CONTRACT_VERSION
    provider_name: str = Field(min_length=1, max_length=64)
    proposed_directions: list[ProposedDirectionCandidate] = Field(
        default_factory=list, max_length=4
    )


@runtime_checkable
class DirectionProposalProvider(Protocol):
    """Future-compatible Layer 5 protocol for M6+ dynamic direction proposals.

    Contract-only in M4.2: the curated 12-direction catalog remains the sole
    runtime candidate source.
    """

    name: str
    contract_version: str

    async def propose(
        self,
        profile: StructuredStudentProfile,
        baseline_candidates: tuple[BaselineDirectionCandidate, ...],
        max_proposals: int = 3,
    ) -> DirectionProposalOutput: ...
