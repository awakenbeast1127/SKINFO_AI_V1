from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from app.catalog import ResourceProfile, load_catalog_dicts
from app.discovery_signals import build_profile_insights
from app.intelligence.contracts import StudentUnderstandingProvider, snapshot_from_profile
from app.intelligence.deterministic_providers import DeterministicUnderstandingProvider
from app.intelligence.orchestrator import DiscoveryExecutionMode, resolve_student_profile
from app.intelligence.projection import project_profile_to_scoring_signals
from app.schemas import (
    DirectionAnalysis,
    DiscoveryDirection,
    DiscoveryRequest,
    DiscoveryResponse,
    DiversitySummary,
    ProfileInsights,
    ProfilePayload,
    ScoreBreakdown,
    ScoreDimension,
    ScoringMeta,
)
from app.scoring import (
    _compute_match_provenance,
    _profile_signals,
    _score_opportunity,
    score_opportunity_with_provenance,
)


def _default_scoring_helpers() -> tuple[Callable[[dict[str, Any]], dict[str, Any]], Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]]]:
    return _profile_signals, _score_opportunity


def build_uncertainties(
    scored_item: dict[str, Any],
    signals: dict[str, Any],
    *,
    provenance: dict[str, list[str]] | None = None,
) -> list[str]:
    """Identify explicit gaps and untested assumptions without equating interest with ability."""
    uncertainties: list[str] = []
    matched_interests = scored_item.get("matchedInterests") or []
    known_skills = scored_item.get("knownSkills") or []
    skill_gaps = scored_item.get("skillGaps") or []
    breakdown = scored_item.get("scoreBreakdown") or {}
    provided_interests = signals.get("interests") or []

    direction_inferred_themes = (
        (provenance or {}).get("inferredThemes")
        if provenance is not None
        else (signals.get("inferred_theme_names") or [])
    )
    profile_has_inferred = bool(signals.get("inferred_theme_names"))
    conflicted_explicit = (provenance or {}).get("conflictedExplicitInterests") or []
    conflicted_written_goals = (provenance or {}).get("conflictedWrittenGoalThemes") or []
    rejected_primary = (provenance or {}).get("rejectedPrimaryTheme") or []
    rejected_norm = {
        str(theme).strip().casefold()
        for theme in (signals.get("rejected_themes") or [])
        if str(theme).strip()
    }
    unconflicted_provided_interests = [
        interest
        for interest in provided_interests
        if str(interest).strip().casefold() not in rejected_norm
    ]

    if matched_interests and not known_skills:
        uncertainties.append(
            f"Self-reported interest in {', '.join(matched_interests[:2])} is an entry curiosity, not proven ability yet."
        )
    elif matched_interests and known_skills:
        uncertainties.append(
            "Self-reported interests and existing skills suggest starting potential, but applying them to this direction remains untested."
        )
    elif conflicted_explicit:
        uncertainties.append(
            f"Conflicting profile signals: {', '.join(conflicted_explicit[:2])} was selected in your interests "
            "while your written notes explicitly rejected related concepts — clarify your preference before prioritizing this direction."
        )
    elif conflicted_written_goals:
        uncertainties.append(
            f"Conflicting profile signals: your written goals referenced {conflicted_written_goals[0]} "
            "while another part of your profile explicitly rejected related concepts — clarify your preference before prioritizing this direction."
        )
    elif rejected_primary:
        uncertainties.append(
            f"Your written notes explicitly rejected {rejected_primary[0]}, which is central to this direction."
        )
    elif unconflicted_provided_interests:
        uncertainties.append(
            f"The current curated catalog could not directly match your interest(s) ({', '.join(unconflicted_provided_interests[:2])}), so targeted exploration beyond this baseline may be helpful."
        )
    elif direction_inferred_themes:
        uncertainties.append(
            "No explicit interest chips were selected; themes inferred from your open-ended wording are exploratory hypotheses, not confirmed interests or proven abilities."
        )
    elif profile_has_inferred:
        uncertainties.append(
            "This direction did not directly match the exploratory themes inferred from your notes, so relevance to your curiosity is unverified."
        )
    elif provided_interests:
        uncertainties.append(
            f"Your selected interest(s) ({', '.join(provided_interests[:2])}) conflicted with explicit rejections in your written notes, so relevance to your curiosity is unverified."
        )
    else:
        uncertainties.append("No specific interests were provided yet, so relevance to your curiosity is unverified.")

    if not matched_interests and not rejected_primary and unconflicted_provided_interests and direction_inferred_themes:
        uncertainties.append(
            "Themes inferred from your open-ended wording are exploratory hypotheses, not confirmed interests or proven abilities."
        )

    if conflicted_explicit and matched_interests:
        uncertainties.append(
            f"Conflicting profile signals: {', '.join(conflicted_explicit[:2])} was selected in your interests "
            "while your written notes explicitly rejected related concepts — clarify your preference before prioritizing this direction."
        )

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


def _selection_reason(
    item: dict[str, Any],
    *,
    provenance: dict[str, list[str]] | None = None,
) -> str:
    cluster = str(item.get("domainCluster") or item.get("id") or "general").replace("-", " ")
    matched_interests = item.get("matchedInterests") or []
    matched_goals = item.get("matchedGoals") or []
    fit_score = int(item.get("fitScore") or 0)

    if matched_interests and fit_score >= 60:
        parts = matched_interests[:2] + matched_goals[:1]
        return f"Strong profile alignment in {cluster} ({', '.join(parts)})."
    if matched_interests:
        return f"Matches your interest in {', '.join(matched_interests[:2])} within {cluster}."
    if matched_goals and not (
        (provenance or {}).get("rejectedPrimaryTheme")
        and not matched_interests
        and not (provenance or {}).get("inferredThemes")
        and fit_score == 0
    ):
        return f"Broadens your options into {cluster} while supporting your goal ({matched_goals[0]})."
    if fit_score > 0:
        prov = provenance or {}
        ind_act_overlap = prov.get("industryActivityOverlap") or []
        ind_act_inferred = prov.get("inferredFromIndustriesActivities") or []
        prompt_inferred = prov.get("inferredFromPrompt") or []
        goal_inferred = prov.get("inferredFromWrittenGoals") or []
        prompt_overlap = prov.get("promptOverlap") or []
        written_goal_overlap = (prov.get("goalOtherOverlap") or []) + (
            prov.get("writtenGoalOverlap") or []
        )

        if ind_act_overlap or ind_act_inferred:
            if ind_act_inferred:
                return (
                    f"Broadens your options across {cluster} based on context from your industries or activities "
                    f"(inferred theme: {', '.join(ind_act_inferred[:2])})."
                )
            return f"Broadens your options across {cluster} based on context from your industries or activities."
        if prompt_inferred:
            return (
                f"Exploratory lead in {cluster} based on inferred theme(s) "
                f"({', '.join(prompt_inferred[:2])}) from your discovery prompt."
            )
        if goal_inferred:
            return (
                f"Exploratory lead in {cluster} based on inferred theme(s) "
                f"({', '.join(goal_inferred[:2])}) from your written goals."
            )
        if prompt_overlap:
            return f"Exploratory lead in {cluster} based on wording from your discovery prompt."
        if written_goal_overlap:
            return f"Exploratory lead in {cluster} based on context from your written goals."
        return f"Broadens your options across {cluster} based on profile context."
    rejected_primary = (provenance or {}).get("rejectedPrimaryTheme") or []
    conflicted_explicit = (provenance or {}).get("conflictedExplicitInterests") or []
    conflicted_written_goals = (provenance or {}).get("conflictedWrittenGoalThemes") or []
    known_skills = item.get("knownSkills") or []
    if rejected_primary:
        skill_suffix = (
            f", though you have transferable skill overlap ({', '.join(known_skills[:2])})"
            if known_skills
            else ""
        )
        if conflicted_explicit:
            return (
                f"Included only as a baseline contrast in {cluster}; your selected interest "
                f"({conflicted_explicit[0]}) conflicts with your written notes, which explicitly rejected "
                f"{rejected_primary[0]}{skill_suffix}."
            )
        if conflicted_written_goals:
            return (
                f"Included only as a baseline contrast in {cluster}; your written goals conflict with "
                f"another part of your profile that explicitly rejected {rejected_primary[0]}{skill_suffix}."
            )
        return (
            f"Included only as a baseline contrast in {cluster}; your notes explicitly rejected "
            f"{rejected_primary[0]}{skill_suffix}."
        )
    if known_skills:
        return (
            f"Included as an accessible baseline direction in {cluster} with transferable skill overlap "
            f"({', '.join(known_skills[:2])}), though no interest or goal matched."
        )
    return f"Included as an accessible baseline direction in {cluster} so options are not narrowed prematurely."


def _feasibility_tiebreaker(item: dict[str, Any]) -> int:
    breakdown = item.get("scoreBreakdown") or {}
    resource_score = int((breakdown.get("resourceCompatibility") or {}).get("score") or 0)
    time_score = int((breakdown.get("timeFeasibility") or {}).get("score") or 0)
    return resource_score + time_score


def select_diverse_directions(
    scored_items: list[dict[str, Any]],
    max_directions: int,
    *,
    provenance_by_id: dict[str, dict[str, list[str]]] | None = None,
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

    prov_lookup = provenance_by_id or {}

    def _is_primary_rejected(item: dict[str, Any]) -> bool:
        prov = prov_lookup.get(str(item.get("id", ""))) or {}
        return bool(prov.get("rejectedPrimaryTheme"))

    ranked_pool = sorted(
        scored_items,
        key=lambda x: (
            x.get("fitScore", 0),
            0 if _is_primary_rejected(x) else 1,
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
        enriched["selectionReason"] = _selection_reason(
            enriched, provenance=prov_lookup.get(str(enriched.get("id", "")))
        )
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
        enriched["selectionReason"] = _selection_reason(
            enriched, provenance=prov_lookup.get(str(enriched.get("id", "")))
        )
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


def _discover_from_signals(
    signals: dict[str, Any],
    *,
    max_directions: int = 6,
    catalog_path: str | Path | None = None,
    score_fn: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]] | None = None,
    mode: DiscoveryExecutionMode = "transparent-rules",
) -> dict[str, Any]:
    if score_fn is None:
        _, score_fn = _default_scoring_helpers()

    catalog_items = load_catalog_dicts(catalog_path)

    scored: list[dict[str, Any]] = []
    provenance_by_id: dict[str, dict[str, list[str]]] = {}
    for raw_item in catalog_items:
        if score_fn is _score_opportunity:
            item, provenance = score_opportunity_with_provenance(raw_item, signals)
        else:
            item = score_fn(raw_item, signals)
            provenance = _compute_match_provenance(raw_item, signals)
        provenance_by_id[str(item.get("id", ""))] = provenance
        item["origin"] = "curated_baseline"
        item["uncertainties"] = build_uncertainties(item, signals, provenance=provenance)
        item["isRejectedContrast"] = bool(provenance.get("rejectedPrimaryTheme"))
        item["hasProfileConflict"] = bool(
            provenance.get("conflictedExplicitInterests")
            or provenance.get("conflictedWrittenGoalThemes")
        )
        scored.append(item)

    selected, diversity_summary = select_diverse_directions(
        scored,
        max_directions,
        provenance_by_id=provenance_by_id,
    )
    profile_insights = build_profile_insights(signals)

    return {
        "mode": mode,
        "disclaimer": (
            "Directions are exploratory options grounded in your profile and a curated baseline catalog — "
            "not career verdicts, proven skill assessments, or verified market forecasts."
        ),
        "diversitySummary": diversity_summary,
        "profileInsights": profile_insights,
        "directions": selected,
    }


def discover_directions(
    profile: dict[str, Any] | ProfilePayload,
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

    profile_dict = profile.model_dump() if isinstance(profile, ProfilePayload) else profile
    signals = signals_fn(profile_dict)
    return _discover_from_signals(
        signals,
        max_directions=max_directions,
        catalog_path=catalog_path,
        score_fn=score_fn,
        mode="transparent-rules",
    )


async def discover_directions_with_providers(
    profile: dict[str, Any] | ProfilePayload,
    *,
    max_directions: int = 6,
    catalog_path: str | Path | None = None,
    deterministic_provider: StudentUnderstandingProvider | None = None,
    supplemental_provider: StudentUnderstandingProvider | None = None,
    timeout_seconds: float = 5.0,
    score_fn: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run Layer 2 -> Layer 4 -> Layer 5 discovery over the curated 12-direction catalog.

    Always runs deterministic_provider first as the non-replaceable M4.1 baseline.
    Curated catalog remains the sole runtime candidate source in M4.2.
    """
    profile_dict = profile.model_dump() if isinstance(profile, ProfilePayload) else profile
    snapshot = snapshot_from_profile(profile_dict)
    baseline_provider = deterministic_provider or DeterministicUnderstandingProvider()

    resolution = await resolve_student_profile(
        snapshot,
        deterministic_provider=baseline_provider,
        supplemental_provider=supplemental_provider,
        timeout_seconds=timeout_seconds,
    )
    signals = project_profile_to_scoring_signals(resolution.profile, snapshot)
    return _discover_from_signals(
        signals,
        max_directions=max_directions,
        catalog_path=catalog_path,
        score_fn=score_fn,
        mode=resolution.mode,
    )
