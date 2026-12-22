from __future__ import annotations

import math
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.catalog import ResourceProfile
from app.evidence import EvidenceAssessmentReport

MAX_LIST_ITEMS = 30
MAX_LIST_ITEM_LENGTH = 100
MAX_LIST_STRING_LENGTH = 1000
MAX_FREE_TEXT_LENGTH = 1000
MAX_GOAL_OTHER_LENGTH = 300
MAX_WEEKLY_HOURS = 168

ALLOWED_EQUIPMENT_VALUES = frozenset({"", "full", "limited", "phone", "none"})
ALLOWED_BUDGET_VALUES = frozenset({"", "none", "some", "tight"})
_INT_STRING_RE = re.compile(r"^[+-]?\d+$")


def _validate_list_or_str(
    value: Any,
    *,
    field_name: str,
    default_list: bool,
    max_items: int = MAX_LIST_ITEMS,
    max_item_length: int = MAX_LIST_ITEM_LENGTH,
    max_str_length: int = MAX_LIST_STRING_LENGTH,
) -> list[str] | str:
    if value is None:
        return [] if default_list else ""
    if isinstance(value, str):
        if len(value) > max_str_length:
            raise ValueError(
                f"{field_name} must be at most {max_str_length} characters."
            )
        return value
    if isinstance(value, list):
        if len(value) > max_items:
            raise ValueError(f"{field_name} must contain at most {max_items} items.")
        for item in value:
            if not isinstance(item, str):
                raise ValueError(f"{field_name} items must be strings.")
            if len(item) > max_item_length:
                raise ValueError(
                    f"Each entry in {field_name} must be at most {max_item_length} characters."
                )
        return value
    raise ValueError(f"{field_name} must be a string or a list of strings.")


def _validate_optional_str(value: Any, *, field_name: str, max_length: int) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a string.")
    if len(value) > max_length:
        raise ValueError(f"{field_name} must be at most {max_length} characters.")
    return value


def _validate_bounded_str_list(
    value: Any,
    *,
    field_name: str,
    max_items: int,
    max_item_length: int,
) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError(f"{field_name} must be a list of strings.")
    if len(value) > max_items:
        raise ValueError(f"{field_name} must contain at most {max_items} items.")
    for item in value:
        if not isinstance(item, str):
            raise ValueError(f"{field_name} items must be strings.")
        if len(item) > max_item_length:
            raise ValueError(
                f"Each entry in {field_name} must be at most {max_item_length} characters."
            )
    return value


class ProfilePayload(BaseModel):
    """Typed, bounded student profile matching onboarding.html and API contracts."""

    model_config = ConfigDict(extra="ignore")

    interests: list[str] | str = Field(default_factory=list)
    customInterests: list[str] | str = Field(default_factory=list)
    discoveryPrompt: str = ""
    industries: str = ""
    activities: str = ""
    technicalSkills: list[str] | str = ""
    softSkills: list[str] | str = ""
    projects: list[str] | str = ""
    achievements: list[str] | str = ""
    goalTypes: list[str] | str = Field(default_factory=list)
    goalOther: str = ""
    shortTermGoals: str = ""
    longTermGoals: str = ""
    weeklyHours: int | str | None = None
    equipment: str = ""
    budget: str = ""
    limitations: str = ""

    @field_validator("interests", "customInterests", "goalTypes", mode="before")
    @classmethod
    def validate_list_default_fields(cls, value: Any, info: Any) -> list[str] | str:
        return _validate_list_or_str(value, field_name=info.field_name, default_list=True)

    @field_validator("technicalSkills", "softSkills", "projects", "achievements", mode="before")
    @classmethod
    def validate_str_default_list_fields(cls, value: Any, info: Any) -> list[str] | str:
        return _validate_list_or_str(value, field_name=info.field_name, default_list=False)

    @field_validator(
        "discoveryPrompt",
        "industries",
        "activities",
        "shortTermGoals",
        "longTermGoals",
        "limitations",
        mode="before",
    )
    @classmethod
    def validate_free_text_fields(cls, value: Any, info: Any) -> str:
        return _validate_optional_str(
            value, field_name=info.field_name, max_length=MAX_FREE_TEXT_LENGTH
        )

    @field_validator("goalOther", mode="before")
    @classmethod
    def validate_goal_other(cls, value: Any) -> str:
        return _validate_optional_str(
            value, field_name="goalOther", max_length=MAX_GOAL_OTHER_LENGTH
        )

    @field_validator("weeklyHours", mode="before")
    @classmethod
    def validate_weekly_hours(cls, value: Any) -> int | str | None:
        if value is None:
            return None
        if isinstance(value, bool):
            raise ValueError("weeklyHours must be an integer between 1 and 168.")
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return ""
            if not _INT_STRING_RE.match(stripped):
                raise ValueError("weeklyHours must be an integer between 1 and 168.")
            hours = int(stripped)
            if not 1 <= hours <= MAX_WEEKLY_HOURS:
                raise ValueError("weeklyHours must be between 1 and 168.")
            return stripped
        if isinstance(value, int):
            if not 1 <= value <= MAX_WEEKLY_HOURS:
                raise ValueError("weeklyHours must be between 1 and 168.")
            return value
        raise ValueError("weeklyHours must be an integer between 1 and 168.")

    @field_validator("equipment", mode="before")
    @classmethod
    def validate_equipment(cls, value: Any) -> str:
        text = _validate_optional_str(value, field_name="equipment", max_length=32)
        if text.strip().lower() not in ALLOWED_EQUIPMENT_VALUES:
            raise ValueError(
                "equipment must be one of: '', 'full', 'limited', 'phone', 'none'."
            )
        return text

    @field_validator("budget", mode="before")
    @classmethod
    def validate_budget(cls, value: Any) -> str:
        text = _validate_optional_str(value, field_name="budget", max_length=32)
        if text.strip().lower() not in ALLOWED_BUDGET_VALUES:
            raise ValueError("budget must be one of: '', 'none', 'some', 'tight'.")
        return text


class OpportunityInput(BaseModel):
    """Bounded opportunity item accepted by POST /api/v1/recommendations."""

    model_config = ConfigDict(extra="ignore")

    id: str = Field(min_length=1, max_length=100)
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    domainCluster: str | None = Field(default=None, max_length=100)
    whyExplore: str | None = Field(default=None, max_length=2000)
    experiment: str | None = Field(default=None, max_length=2000)
    learningPotential: str | None = Field(default=None, max_length=1000)
    practicalAccessibility: str | None = Field(default=None, max_length=1000)
    skills: list[str] = Field(default_factory=list)
    paths: list[str] = Field(default_factory=list)
    interestTags: list[str] = Field(default_factory=list)
    goalTags: list[str] = Field(default_factory=list)
    nextExplorationSteps: list[str] = Field(default_factory=list)
    resourceProfile: ResourceProfile | None = None

    @field_validator("id", "title", mode="after")
    @classmethod
    def validate_non_blank_required_text(cls, value: str, info: Any) -> str:
        if not value.strip():
            raise ValueError(f"{info.field_name} must not be blank.")
        return value

    @field_validator("skills", "interestTags", "goalTags", mode="before")
    @classmethod
    def validate_tag_lists(cls, value: Any, info: Any) -> list[str]:
        return _validate_bounded_str_list(
            value, field_name=info.field_name, max_items=30, max_item_length=100
        )

    @field_validator("paths", mode="before")
    @classmethod
    def validate_paths(cls, value: Any) -> list[str]:
        return _validate_bounded_str_list(
            value, field_name="paths", max_items=20, max_item_length=200
        )

    @field_validator("nextExplorationSteps", mode="before")
    @classmethod
    def validate_next_steps(cls, value: Any) -> list[str]:
        return _validate_bounded_str_list(
            value, field_name="nextExplorationSteps", max_items=20, max_item_length=500
        )


class RawSourceInput(BaseModel):
    """Bounded source item accepted by POST /api/v1/research/evaluate."""

    model_config = ConfigDict(extra="ignore")

    id: str | None = Field(default=None, max_length=120)
    title: str = Field(default="", max_length=500)
    url: str = Field(default="", max_length=2048)
    snippet: str | None = Field(default=None, max_length=4000)
    content: str | None = Field(default=None, max_length=4000)
    sourceDomain: str | None = Field(default=None, max_length=255)
    source_domain: str | None = Field(default=None, max_length=255)
    publishedDate: str | None = Field(default=None, max_length=64)
    published_date: str | None = Field(default=None, max_length=64)
    score: float | None = Field(default=None)

    @field_validator("score", mode="before")
    @classmethod
    def validate_score(cls, value: Any) -> float | None:
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("score must be a finite number.")
        numeric = float(value)
        if not math.isfinite(numeric) or numeric < 0.0 or numeric > 100.0:
            raise ValueError("score must be between 0 and 100.")
        return numeric

    @model_validator(mode="after")
    def validate_has_observable_content(self) -> RawSourceInput:
        text = self.snippet if self.snippet is not None else (self.content or "")
        if not (self.title.strip() or self.url.strip() or text.strip()):
            raise ValueError("Each source must include at least a title, url, or snippet.")
        return self


class RecommendationRequest(BaseModel):
    profile: ProfilePayload = Field(default_factory=ProfilePayload)
    opportunities: list[OpportunityInput] = Field(min_length=1, max_length=30)


class DiscoveryRequest(BaseModel):
    profile: ProfilePayload = Field(default_factory=ProfilePayload)
    maxDirections: int = Field(default=6, ge=1, le=12)


class ResearchRequest(BaseModel):
    query: str = Field(min_length=8, max_length=400)
    max_results: int = Field(default=5, ge=1, le=8)
    topic: Literal["general", "news", "finance"] = "general"
    time_range: Literal["day", "week", "month", "year"] | None = None


class EvidenceEvaluationRequest(BaseModel):
    query: str = Field(min_length=3, max_length=400)
    sources: list[RawSourceInput] = Field(default_factory=list, max_length=50)


class ScoreDimension(BaseModel):
    score: int
    max: int
    status: str
    detail: str
    includedInProfileFit: bool | None = None


class ScoreBreakdown(BaseModel):
    interestAlignment: ScoreDimension
    goalAlignment: ScoreDimension
    skillAlignment: ScoreDimension
    resourceCompatibility: ScoreDimension
    timeFeasibility: ScoreDimension


class ScoringMeta(BaseModel):
    profileFitScore: int
    earnedAlignmentPoints: int
    effectiveDenominator: int
    includedDimensions: list[str]
    excludedDimensions: list[str]
    executionFeasibilitySeparate: bool
    explanation: str


class DirectionAnalysis(BaseModel):
    summary: str
    strengths: list[str]
    nextSteps: list[str]
    caveat: str


class ExtractedTheme(BaseModel):
    theme: str = Field(min_length=1, max_length=100)
    source: Literal["explicit_interest", "inferred_natural_language"]
    matchedCues: list[str] = Field(default_factory=list, max_length=8)
    note: str = Field(default="", max_length=240)

    @field_validator("matchedCues", mode="before")
    @classmethod
    def validate_matched_cues(cls, value: Any) -> list[str]:
        return _validate_bounded_str_list(
            value, field_name="matchedCues", max_items=8, max_item_length=80
        )


class ActiveConstraint(BaseModel):
    kind: Literal["weekly_hours", "equipment", "budget", "personal_consideration"]
    level: Literal["tight", "constrained", "adaptable", "noted"]
    label: str = Field(min_length=1, max_length=100)
    detail: str = Field(min_length=1, max_length=280)


class MissingSignal(BaseModel):
    field: Literal["interests", "goals", "skills", "weeklyHours", "equipment", "budget"]
    label: str = Field(min_length=1, max_length=100)
    detail: str = Field(min_length=1, max_length=280)


class RejectedThemeSummary(BaseModel):
    theme: str = Field(min_length=1, max_length=100)
    scope: Literal["field", "activity"] = "field"
    matchedCues: list[str] = Field(default_factory=list, max_length=8)
    note: str = Field(default="", max_length=240)

    @field_validator("matchedCues", mode="before")
    @classmethod
    def validate_matched_cues(cls, value: Any) -> list[str]:
        return _validate_bounded_str_list(
            value, field_name="matchedCues", max_items=8, max_item_length=80
        )


class ProfileConflictSummary(BaseModel):
    conflictId: str = Field(min_length=1, max_length=80)
    kind: Literal[
        "explicit_interest_vs_rejection",
        "written_goal_vs_rejection",
        "positive_vs_negative_notes",
        "reflection_vs_profile",
    ]
    topic: str = Field(min_length=1, max_length=100)
    summary: str = Field(min_length=1, max_length=280)
    clarificationQuestion: str = Field(min_length=1, max_length=240)


class ProfileInsights(BaseModel):
    explicitInterests: list[str] = Field(default_factory=list, max_length=30)
    inferredThemes: list[ExtractedTheme] = Field(default_factory=list, max_length=12)
    extractedThemes: list[ExtractedTheme] = Field(default_factory=list, max_length=24)
    rejectedThemes: list[RejectedThemeSummary] = Field(default_factory=list, max_length=16)
    conflicts: list[ProfileConflictSummary] = Field(default_factory=list, max_length=10)
    activeConstraints: list[ActiveConstraint] = Field(default_factory=list, max_length=8)
    missingSignals: list[MissingSignal] = Field(default_factory=list, max_length=8)
    summaryNote: str = Field(default="", max_length=320)

    @field_validator("explicitInterests", mode="before")
    @classmethod
    def validate_explicit_interests(cls, value: Any) -> list[str]:
        return _validate_bounded_str_list(
            value, field_name="explicitInterests", max_items=30, max_item_length=100
        )


class DiversitySummary(BaseModel):
    totalCandidatesEvaluated: int
    selectedCount: int
    distinctClustersRepresented: list[str]
    clusterCount: int
    note: str


class ScoredRecommendation(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str
    title: str
    description: str
    fitScore: int
    matchedInterests: list[str]
    matchedGoals: list[str]
    knownSkills: list[str]
    skillGaps: list[str]
    scoringMeta: ScoringMeta
    scoreBreakdown: ScoreBreakdown
    analysis: DirectionAnalysis


class DiscoveryDirection(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str
    domainCluster: str
    title: str
    description: str
    whyExplore: str
    skills: list[str]
    paths: list[str]
    experiment: str
    adaptedExperiment: str | None = Field(default=None, max_length=1000)
    interestTags: list[str]
    goalTags: list[str]
    learningPotential: str
    practicalAccessibility: str
    resourceProfile: ResourceProfile
    nextExplorationSteps: list[str] = Field(default_factory=list)
    fitScore: int
    matchedInterests: list[str]
    matchedGoals: list[str]
    knownSkills: list[str]
    skillGaps: list[str]
    scoringMeta: ScoringMeta
    scoreBreakdown: ScoreBreakdown
    analysis: DirectionAnalysis
    origin: str
    uncertainties: list[str]
    selectionReason: str
    isRejectedContrast: bool = False
    hasProfileConflict: bool = False


class HealthResponse(BaseModel):
    status: Literal["ok"]
    version: str
    llmConfigured: bool
    researchConfigured: bool
    researchProvider: str | None = None
    mode: Literal["llm-assisted", "transparent-rules"]


class RecommendationsResponse(BaseModel):
    mode: Literal["llm-assisted", "transparent-rules"]
    disclaimer: str
    recommendations: list[ScoredRecommendation]


class DiscoveryResponse(BaseModel):
    mode: Literal["transparent-rules", "hybrid"]
    disclaimer: str
    diversitySummary: DiversitySummary
    profileInsights: ProfileInsights | None = None
    directions: list[DiscoveryDirection]


class ResearchSearchSource(BaseModel):
    title: str
    url: str
    snippet: str
    score: float | None = None
    publishedDate: str | None = None
    sourceDomain: str | None = None


class ResearchSearchResponse(BaseModel):
    status: Literal["ok"]
    provider: str
    query: str
    sources: list[ResearchSearchSource]
    evidence_note: str


class EvidenceEvaluationResponse(EvidenceAssessmentReport):
    """Explicit response contract for POST /api/v1/research/evaluate."""
