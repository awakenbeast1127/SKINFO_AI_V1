from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.catalog import ResourceProfile, load_catalog_dicts


class DiscoveryRequest(BaseModel):
    profile: dict[str, Any] = Field(default_factory=dict)
    maxDirections: int = Field(default=6, ge=1, le=12)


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


class DiversitySummary(BaseModel):
    totalCandidatesEvaluated: int
    selectedCount: int
    distinctClustersRepresented: list[str]
    clusterCount: int
    note: str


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


class DiscoveryResponse(BaseModel):
    mode: Literal["transparent-rules"]
    disclaimer: str
    diversitySummary: DiversitySummary
    directions: list[DiscoveryDirection]


def _default_scoring_helpers() -> tuple[Callable[[dict[str, Any]], dict[str, Any]], Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]]]:
    from app.main import _profile_signals, _score_opportunity

    return _profile_signals, _score_opportunity


def build_uncertainties(scored_item: dict[str, Any], signals: dict[str, Any]) -> list[str]:
    """Identify explicit gaps and untested assumptions without equating interest with ability."""
    uncertainties: list[str] = []
    matched_interests = scored_item.get("matchedInterests") or []
    known_skills = scored_item.get("knownSkills") or []
    skill_gaps = scored_item.get("skillGaps") or []
    breakdown = scored_item.get("scoreBreakdown") or {}
    provided_interests = signals.get("interests") or []

    if matched_interests and not known_skills:
        uncertainties.append(
            f"Self-reported interest in {', '.join(matched_interests[:2])} is an entry curiosity, not proven ability yet."
        )
    elif matched_interests and known_skills:
        uncertainties.append(
            "Self-reported interests and existing skills suggest starting potential, but applying them to this direction remains untested."
        )
    elif provided_interests:
        uncertainties.append(
            f"The current curated catalog could not directly match your interest(s) ({', '.join(provided_interests[:2])}), so targeted exploration beyond this baseline may be helpful."
        )
    else:
        uncertainties.append("No specific interests were provided yet, so relevance to your curiosity is unverified.")

    if skill_gaps:
        uncertainties.append(
            f"Key skills ({', '.join(skill_gaps[:3])}) have not been demonstrated in your profile yet."
        )

    resource_status = (breakdown.get("resourceCompatibility") or {}).get("status")
    time_status = (breakdown.get("timeFeasibility") or {}).get("status")
    if resource_status == "constrained" or time_status == "tight":
        uncertainties.append(
            "Current device or weekly-time constraints introduce execution uncertainty and may require smaller exploration steps."
        )

    uncertainties.append(
        "Real-world demand, day-to-day work reality, and personal enjoyment have not been validated through research or a practical experiment yet."
    )
    return uncertainties


def _selection_reason(item: dict[str, Any]) -> str:
    cluster = str(item.get("domainCluster") or item.get("id") or "general").replace("-", " ")
    matched_interests = item.get("matchedInterests") or []
    matched_goals = item.get("matchedGoals") or []
    fit_score = int(item.get("fitScore") or 0)

    if matched_interests and fit_score >= 60:
        parts = matched_interests[:2] + matched_goals[:1]
        return f"Strong profile alignment in {cluster} ({', '.join(parts)})."
    if matched_interests:
        return f"Matches your interest in {', '.join(matched_interests[:2])} within {cluster}."
    if matched_goals:
        return f"Broadens your options into {cluster} while supporting your goal ({matched_goals[0]})."
    if fit_score > 0:
        return f"Broadens your options across {cluster} based on context from your industries or activities."
    return f"Included as an accessible baseline direction in {cluster} so options are not narrowed prematurely."


def _feasibility_tiebreaker(item: dict[str, Any]) -> int:
    breakdown = item.get("scoreBreakdown") or {}
    resource_score = int((breakdown.get("resourceCompatibility") or {}).get("score") or 0)
    time_score = int((breakdown.get("timeFeasibility") or {}).get("score") or 0)
    return resource_score + time_score


def select_diverse_directions(
    scored_items: list[dict[str, Any]],
    max_directions: int,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Select directions using cluster-diverse round-robin without collapsing to a single niche."""
    if max_directions <= 0 or not scored_items:
        return [], {
            "totalCandidatesEvaluated": len(scored_items),
            "selectedCount": 0,
            "distinctClustersRepresented": [],
            "clusterCount": 0,
            "note": "No candidate directions were available.",
        }

    ranked_pool = sorted(
        scored_items,
        key=lambda x: (
            x.get("fitScore", 0),
            len(x.get("matchedInterests") or []),
            len(x.get("matchedGoals") or []),
            len(x.get("knownSkills") or []),
            _feasibility_tiebreaker(x),
        ),
        reverse=True,
    )

    selected: list[dict[str, Any]] = []
    selected_ids: set[str] = set()
    used_clusters: set[str] = set()

    # Pass 1: take the strongest representative from distinct domain clusters first.
    for item in ranked_pool:
        if len(selected) >= max_directions:
            break
        cluster = str(item.get("domainCluster") or item.get("id"))
        if cluster in used_clusters:
            continue
        enriched = dict(item)
        enriched["selectionReason"] = _selection_reason(enriched)
        selected.append(enriched)
        selected_ids.add(enriched["id"])
        used_clusters.add(cluster)

    # Pass 2: if slots remain, fill in highest-scoring remaining directions.
    for item in ranked_pool:
        if len(selected) >= max_directions:
            break
        if item["id"] in selected_ids:
            continue
        enriched = dict(item)
        enriched["selectionReason"] = _selection_reason(enriched)
        selected.append(enriched)
        selected_ids.add(enriched["id"])

    clusters_order: list[str] = []
    for item in selected:
        c = str(item.get("domainCluster") or item.get("id"))
        if c not in clusters_order:
            clusters_order.append(c)

    summary = {
        "totalCandidatesEvaluated": len(scored_items),
        "selectedCount": len(selected),
        "distinctClustersRepresented": clusters_order,
        "clusterCount": len(clusters_order),
        "note": (
            f"Selected {len(selected)} directions spanning {len(clusters_order)} distinct domain cluster(s) "
            "to keep exploration open rather than prematurely assigning a single label."
        ),
    }
    return selected, summary


def discover_directions(
    profile: dict[str, Any],
    *,
    max_directions: int = 6,
    catalog_path: str | Path | None = None,
    signals_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    score_fn: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Deterministically generate, score, diversify, and annotate discovery directions."""
    if signals_fn is None or score_fn is None:
        default_signals_fn, default_score_fn = _default_scoring_helpers()
        signals_fn = signals_fn or default_signals_fn
        score_fn = score_fn or default_score_fn

    signals = signals_fn(profile)
    catalog_items = load_catalog_dicts(catalog_path)

    scored: list[dict[str, Any]] = []
    for raw_item in catalog_items:
        item = score_fn(raw_item, signals)
        item["origin"] = "curated_baseline"
        item["uncertainties"] = build_uncertainties(item, signals)
        scored.append(item)

    selected, diversity_summary = select_diverse_directions(scored, max_directions)

    return {
        "mode": "transparent-rules",
        "disclaimer": (
            "Directions are exploratory options grounded in your profile and a curated baseline catalog — "
            "not career verdicts, proven skill assessments, or verified market forecasts."
        ),
        "diversitySummary": diversity_summary,
        "directions": selected,
    }
