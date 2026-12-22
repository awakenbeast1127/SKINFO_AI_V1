from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import uuid

from pydantic import ValidationError

from app.discovery_signals import _LEXICON_BY_THEME, _strip_rejected_terms
from app.intelligence.contracts import (
    PROVIDER_CONTRACT_VERSION,
    StudentInputSnapshot,
    UnderstandingProposal,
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
from app.scoring import _dedupe_preserve, _normalise, _split_experience_clauses

_WRITTEN_GOAL_FIELDS: frozenset[str] = frozenset(
    {"shortTermGoals", "longTermGoals", "goalOther"}
)

_CANONICAL_THEMES_BY_NORM: dict[str, str] = {
    theme.casefold(): theme for theme in _LEXICON_BY_THEME
}


def _norm_ws_cf(text: str) -> str:
    return " ".join(str(text or "").split()).casefold()


def _canonicalize_theme(value: str | None) -> str | None:
    if not value:
        return None
    cleaned = str(value).strip()
    if not cleaned:
        return None
    return _CANONICAL_THEMES_BY_NORM.get(cleaned.casefold())


def verify_provenance_grounding(
    provenance: ProvenanceRef,
    snapshot: StudentInputSnapshot,
    *,
    require_excerpt: bool = True,
) -> bool:
    """Verify that a ProvenanceRef's evidence_excerpt and optional offsets belong to its cited field.

    Important epistemic distinction:
    Passing this check establishes evidence authenticity (the cited substring and
    character span genuinely exist inside the cited student input field), NOT
    semantic correctness of the provider's interpretation.
    """
    raw_value = snapshot.get_source_field_value(provenance.source_field)

    if isinstance(raw_value, tuple):
        non_empty_entries = [entry for entry in raw_value if entry.strip()]
        if not non_empty_entries:
            return False
        # Character offsets are only defined for single-string fields, not tuple fields.
        if provenance.span_start is not None or provenance.span_end is not None:
            return False
        excerpt = provenance.evidence_excerpt.strip()
        if not excerpt:
            return not require_excerpt
        norm_excerpt = _norm_ws_cf(excerpt)
        if len(norm_excerpt) < 2:
            return False
        return any(norm_excerpt in _norm_ws_cf(entry) for entry in non_empty_entries)

    raw_text = str(raw_value or "")
    if not raw_text.strip():
        return False

    excerpt = provenance.evidence_excerpt.strip()
    if not excerpt:
        if provenance.span_start is not None or provenance.span_end is not None:
            return False
        return not require_excerpt

    norm_excerpt = _norm_ws_cf(excerpt)
    if len(norm_excerpt) < 2:
        return False

    has_start = provenance.span_start is not None
    has_end = provenance.span_end is not None
    if has_start != has_end:
        return False

    if has_start and has_end:
        start = provenance.span_start
        end = provenance.span_end
        assert start is not None and end is not None
        if start < 0 or end <= start or end > len(raw_text):
            return False
        sliced = raw_text[start:end]
        if _norm_ws_cf(sliced) != norm_excerpt:
            return False
        return True

    return norm_excerpt in _norm_ws_cf(raw_text)


def _filter_grounded_provenance(
    refs: list[ProvenanceRef],
    snapshot: StudentInputSnapshot,
    *,
    require_excerpt: bool = True,
) -> list[ProvenanceRef]:
    return [
        ref
        for ref in refs
        if verify_provenance_grounding(ref, snapshot, require_excerpt=require_excerpt)
    ]


@dataclass(frozen=True)
class ProfileMergeResult:
    """Outcome of Layer 4 deterministic validation and authoritative profile merge."""

    profile: StructuredStudentProfile
    supplemental_accepted_count: int = 0
    dropped_ungrounded_count: int = 0
    rejected_proposal_reason: str | None = None


def _build_confirmed_explicit_interests(snapshot: StudentInputSnapshot) -> list[InterestSignal]:
    confirmed: list[InterestSignal] = []
    seen: set[str] = set()
    for field_name, items in (
        ("interests", snapshot.interests),
        ("customInterests", snapshot.custom_interests),
    ):
        for item in items:
            norm = _normalise(item)
            if not norm or norm in seen:
                continue
            seen.add(norm)
            confirmed.append(
                InterestSignal(
                    topic=item,
                    canonical_theme=_canonicalize_theme(item),
                    confirmation="student_confirmed",
                    confidence=None,
                    provenance=[
                        ProvenanceRef(
                            source_field=field_name,  # type: ignore[arg-type]
                            source_type="explicit_user",
                            evidence_excerpt=item[:240],
                            matched_evidence=[item[:80]],
                        )
                    ],
                )
            )
    return confirmed[:30]


def _build_confirmed_goals(snapshot: StudentInputSnapshot) -> list[GoalSignal]:
    goals: list[GoalSignal] = []
    seen: set[str] = set()
    for goal in _dedupe_preserve(list(snapshot.goal_types)):
        norm = _normalise(goal)
        if not norm or norm in seen:
            continue
        seen.add(norm)
        goals.append(
            GoalSignal(
                label=goal[:200],
                kind="generic_aspiration",
                horizon="unspecified",
                canonical_theme=None,
                provenance=[
                    ProvenanceRef(
                        source_field="goalTypes",
                        source_type="explicit_user",
                        evidence_excerpt=goal[:240],
                        matched_evidence=[goal[:80]],
                    )
                ],
            )
        )
    if snapshot.goal_other:
        norm = _normalise(snapshot.goal_other)
        if norm and norm not in seen:
            seen.add(norm)
            goals.append(
                GoalSignal(
                    label=snapshot.goal_other[:200],
                    kind="domain_specific_goal",
                    horizon="unspecified",
                    canonical_theme=_canonicalize_theme(snapshot.goal_other),
                    provenance=[
                        ProvenanceRef(
                            source_field="goalOther",
                            source_type="explicit_user",
                            evidence_excerpt=snapshot.goal_other[:240],
                            span_start=0,
                            span_end=min(len(snapshot.goal_other), 240),
                            matched_evidence=[],
                        )
                    ],
                )
            )
    return goals[:20]


def _build_confirmed_abilities(snapshot: StudentInputSnapshot) -> list[AbilitySignal]:
    abilities: list[AbilitySignal] = []
    seen: set[str] = set()
    field_specs: tuple[tuple[str, str | tuple[str, ...], str], ...] = (
        ("technicalSkills", snapshot.raw_technical_skills, "self_reported_skill"),
        ("softSkills", snapshot.raw_soft_skills, "self_reported_skill"),
        ("projects", snapshot.raw_projects, "project_demonstrated"),
        ("achievements", snapshot.raw_achievements, "project_demonstrated"),
    )
    for field_name, raw_val, level in field_specs:
        entries = _split_experience_clauses(
            list(raw_val) if isinstance(raw_val, tuple) else raw_val
        )
        for clause in entries:
            norm = _normalise(clause)
            if not norm or norm in seen or len(abilities) >= 40:
                continue
            seen.add(norm)
            excerpt = clause[:240]
            span_start: int | None = None
            span_end: int | None = None
            if isinstance(raw_val, str):
                idx = raw_val.casefold().find(excerpt.casefold())
                if idx != -1:
                    span_start = idx
                    span_end = idx + len(excerpt)
            abilities.append(
                AbilitySignal(
                    skill=clause[:100],
                    evidence_level=level,  # type: ignore[arg-type]
                    provenance=[
                        ProvenanceRef(
                            source_field=field_name,  # type: ignore[arg-type]
                            source_type="explicit_user",
                            evidence_excerpt=excerpt,
                            span_start=span_start,
                            span_end=span_end,
                            matched_evidence=[],
                        )
                    ],
                )
            )
    return abilities


def _build_confirmed_constraints(snapshot: StudentInputSnapshot) -> ConstraintProfile:
    equipment = snapshot.equipment if snapshot.equipment in {"", "full", "limited", "phone", "none"} else ""
    budget = snapshot.budget if snapshot.budget in {"", "none", "some", "tight"} else ""
    return ConstraintProfile(
        weekly_hours=snapshot.weekly_hours,
        equipment=equipment,  # type: ignore[arg-type]
        budget=budget,  # type: ignore[arg-type]
        limitations=snapshot.limitations[:1000],
    )


def merge_understanding_proposals(
    snapshot: StudentInputSnapshot,
    deterministic_proposal: UnderstandingProposal,
    supplemental_proposal: UnderstandingProposal | None = None,
) -> ProfileMergeResult:
    """Layer 4 authoritative validation, grounding, conflict detection, and profile merge.

    Pure and synchronous: never performs async I/O or calls providers.
    Preserves all student-confirmed facts, hard constraints, and M4.1 field rejections.
    """
    explicit_interests = _build_confirmed_explicit_interests(snapshot)
    explicit_norm = {_normalise(sig.topic) for sig in explicit_interests}
    confirmed_goals = _build_confirmed_goals(snapshot)
    confirmed_abilities = _build_confirmed_abilities(snapshot)
    constraints = _build_confirmed_constraints(snapshot)

    provider_sources: list[str] = [deterministic_proposal.provider_name]

    # Start from deterministic baseline proposal (always trusted baseline)
    rejections: list[RejectionSignal] = list(deterministic_proposal.proposed_rejections)
    seen_rejections: set[tuple[str, str]] = {
        (_normalise(r.canonical_theme or r.target), r.scope) for r in rejections
    }
    inferred_interests: list[InterestSignal] = [
        sig
        for sig in deterministic_proposal.proposed_inferred_interests
        if _normalise(sig.canonical_theme or sig.topic) not in explicit_norm
    ]
    seen_inferred: set[str] = {
        _normalise(sig.canonical_theme or sig.topic) for sig in inferred_interests
    }
    conditional_willingness: list[ConditionalWillingnessSignal] = list(
        deterministic_proposal.proposed_conditional_willingness
    )
    abilities: list[AbilitySignal] = list(confirmed_abilities)
    for cue in deterministic_proposal.proposed_ability_cues:
        if len(abilities) < 40:
            abilities.append(cue)
    goals: list[GoalSignal] = list(confirmed_goals)
    conflicts: list[ProfileConflict] = list(deterministic_proposal.proposed_conflicts)
    seen_conflicts: set[tuple[str, str]] = {
        (c.kind, _normalise(c.topic)) for c in conflicts
    }

    positive_text_by_field: dict[str, str] = dict(
        deterministic_proposal.positive_text_by_field or {}
    )

    supplemental_accepted = 0
    dropped_ungrounded = 0
    rejected_proposal_reason: str | None = None

    validated_supplemental: UnderstandingProposal | None = None
    if supplemental_proposal is not None:
        try:
            validated_supplemental = UnderstandingProposal.model_validate(
                supplemental_proposal.model_dump()
                if isinstance(supplemental_proposal, UnderstandingProposal)
                else supplemental_proposal
            )
            if validated_supplemental.contract_version != PROVIDER_CONTRACT_VERSION:
                rejected_proposal_reason = "unsupported_contract_version"
                validated_supplemental = None
        except ValidationError:
            rejected_proposal_reason = "invalid_proposal_schema"
            validated_supplemental = None

    newly_added_field_rejection_themes: set[str] = set()

    if validated_supplemental is not None:
        # 1. Ground and merge supplemental rejections (field and activity scopes preserved distinctly)
        for rej in validated_supplemental.proposed_rejections:
            grounded_refs = _filter_grounded_provenance(
                rej.provenance, snapshot, require_excerpt=True
            )
            if not grounded_refs:
                dropped_ungrounded += 1
                continue
            canonical = _canonicalize_theme(rej.canonical_theme or rej.target)
            key = (_normalise(canonical or rej.target), rej.scope)
            if key in seen_rejections or len(rejections) >= 16:
                continue
            seen_rejections.add(key)
            accepted_rej = RejectionSignal(
                target=rej.target,
                canonical_theme=canonical if rej.scope == "field" else rej.canonical_theme,
                scope=rej.scope,
                strength=rej.strength,
                provenance=grounded_refs[:6],
            )
            rejections.append(accepted_rej)
            supplemental_accepted += 1
            if accepted_rej.scope == "field" and canonical:
                newly_added_field_rejection_themes.add(canonical)

        # Active field-level rejection themes (deterministic + validated supplemental)
        field_rejected_norm = {
            _normalise(r.canonical_theme or r.target)
            for r in rejections
            if r.scope == "field"
        }

        # Drop any inferred interest invalidated by a newly accepted field rejection,
        # recording a written_goal_vs_rejection conflict when a written goal is involved.
        if newly_added_field_rejection_themes:
            newly_added_rej_by_norm = {
                _normalise(r.canonical_theme or r.target): r
                for r in rejections
                if r.scope == "field"
                and _normalise(r.canonical_theme or r.target)
                in {_normalise(t) for t in newly_added_field_rejection_themes}
            }
            kept_inferred: list[InterestSignal] = []
            for sig in inferred_interests:
                sig_norm = _normalise(sig.canonical_theme or sig.topic)
                if sig_norm in field_rejected_norm:
                    matching_rej = newly_added_rej_by_norm.get(sig_norm)
                    sig_has_goal = any(
                        ref.source_field in _WRITTEN_GOAL_FIELDS for ref in sig.provenance
                    )
                    rej_has_goal = bool(
                        matching_rej
                        and any(
                            ref.source_field in _WRITTEN_GOAL_FIELDS
                            for ref in matching_rej.provenance
                        )
                    )
                    if sig_has_goal or rej_has_goal:
                        conflict_topic = sig.canonical_theme or sig.topic
                        c_key = ("written_goal_vs_rejection", _normalise(conflict_topic))
                        if c_key not in seen_conflicts and len(conflicts) < 10:
                            seen_conflicts.add(c_key)
                            combined_prov = list(sig.provenance[:2])
                            if matching_rej is not None:
                                combined_prov.extend(matching_rej.provenance[:2])
                            conflicts.append(
                                ProfileConflict(
                                    conflict_id=f"written-goal-conflict:{_normalise(conflict_topic)}",
                                    kind="written_goal_vs_rejection",
                                    topic=conflict_topic,
                                    summary=(
                                        f"Written goals referenced {conflict_topic} while another part of the profile "
                                        "explicitly rejected related concepts."
                                    ),
                                    clarification_question=(
                                        f"Your written goals and rejection notes conflict around {conflict_topic} — "
                                        "would you prefer to avoid it completely or explore a specific angle?"
                                    ),
                                    provenance=combined_prov[:6],
                                )
                            )
                else:
                    kept_inferred.append(sig)
            inferred_interests = kept_inferred
            seen_inferred = {
                _normalise(sig.canonical_theme or sig.topic) for sig in inferred_interests
            }
            # Strip newly rejected field-theme lexicons from positive overlap text
            extra_strip_terms: set[str] = set()
            for theme_name in newly_added_field_rejection_themes:
                extra_strip_terms.add(theme_name)
                extra_strip_terms.update(_LEXICON_BY_THEME.get(theme_name, ()))
            if extra_strip_terms:
                frozen_terms = frozenset(extra_strip_terms)
                positive_text_by_field = {
                    field_name: _strip_rejected_terms(text, frozen_terms)
                    for field_name, text in positive_text_by_field.items()
                }

        # 2. Ground and merge supplemental inferred interests (never student_confirmed)
        for sig in validated_supplemental.proposed_inferred_interests:
            grounded_refs = _filter_grounded_provenance(
                sig.provenance, snapshot, require_excerpt=True
            )
            if not grounded_refs:
                dropped_ungrounded += 1
                continue
            canonical = _canonicalize_theme(sig.canonical_theme or sig.topic)
            norm_key = _normalise(canonical or sig.topic)
            if norm_key in explicit_norm:
                continue
            if norm_key in field_rejected_norm:
                # If positive supplemental inference came from a written-goal field while theme is
                # rejected at field level, record written_goal_vs_rejection conflict honestly.
                if any(ref.source_field in _WRITTEN_GOAL_FIELDS for ref in grounded_refs):
                    conflict_topic = canonical or sig.topic
                    c_key = ("written_goal_vs_rejection", _normalise(conflict_topic))
                    if c_key not in seen_conflicts and len(conflicts) < 10:
                        seen_conflicts.add(c_key)
                        conflicts.append(
                            ProfileConflict(
                                conflict_id=f"written-goal-conflict:{_normalise(conflict_topic)}",
                                kind="written_goal_vs_rejection",
                                topic=conflict_topic,
                                summary=(
                                    f"Written goals referenced {conflict_topic} while another part of the profile "
                                    "explicitly rejected related concepts."
                                ),
                                clarification_question=(
                                    f"Your written goals and rejection notes conflict around {conflict_topic} — "
                                    "would you prefer to avoid it completely or explore a specific angle?"
                                ),
                                provenance=grounded_refs[:4],
                            )
                        )
                        supplemental_accepted += 1
                continue
            if norm_key in seen_inferred or len(inferred_interests) >= 16:
                continue
            seen_inferred.add(norm_key)
            inferred_interests.append(
                InterestSignal(
                    topic=canonical or sig.topic,
                    canonical_theme=canonical,
                    confirmation="system_inferred",
                    confidence=sig.confidence or "medium",
                    provenance=grounded_refs[:6],
                )
            )
            supplemental_accepted += 1

        # 3. Ground and merge conditional willingness (non-scoring nuance)
        for cw in validated_supplemental.proposed_conditional_willingness:
            grounded_refs = _filter_grounded_provenance(
                cw.provenance, snapshot, require_excerpt=True
            )
            if not grounded_refs:
                dropped_ungrounded += 1
                continue
            if len(conditional_willingness) >= 16:
                continue
            conditional_willingness.append(
                ConditionalWillingnessSignal(
                    topic=cw.topic,
                    canonical_theme=_canonicalize_theme(cw.canonical_theme or cw.topic),
                    condition=cw.condition,
                    intent_kind=cw.intent_kind,
                    provenance=grounded_refs[:6],
                )
            )
            supplemental_accepted += 1

        # 4. Ground and merge supplemental written goals
        seen_goal_labels = {_normalise(g.label) for g in goals}
        for wg in validated_supplemental.proposed_written_goals:
            grounded_refs = _filter_grounded_provenance(
                wg.provenance, snapshot, require_excerpt=True
            )
            if not grounded_refs:
                dropped_ungrounded += 1
                continue
            canonical = _canonicalize_theme(wg.canonical_theme or wg.label)
            if canonical and _normalise(canonical) in field_rejected_norm:
                c_key = ("written_goal_vs_rejection", _normalise(canonical))
                if c_key not in seen_conflicts and len(conflicts) < 10:
                    seen_conflicts.add(c_key)
                    conflicts.append(
                        ProfileConflict(
                            conflict_id=f"written-goal-conflict:{_normalise(canonical)}",
                            kind="written_goal_vs_rejection",
                            topic=canonical,
                            summary=(
                                f"Written goals referenced {canonical} while another part of the profile "
                                "explicitly rejected related concepts."
                            ),
                            clarification_question=(
                                f"Your written goals and rejection notes conflict around {canonical} — "
                                "would you prefer to avoid it completely or explore a specific angle?"
                            ),
                            provenance=grounded_refs[:4],
                        )
                    )
                    supplemental_accepted += 1
                continue
            norm_label = _normalise(wg.label)
            if norm_label in seen_goal_labels or len(goals) >= 20:
                continue
            seen_goal_labels.add(norm_label)
            goals.append(
                GoalSignal(
                    label=wg.label,
                    kind=wg.kind,
                    horizon=wg.horizon,
                    canonical_theme=canonical,
                    provenance=grounded_refs[:6],
                )
            )
            supplemental_accepted += 1

        # 5. Ground and merge supplemental ability cues
        for ab in validated_supplemental.proposed_ability_cues:
            grounded_refs = _filter_grounded_provenance(
                ab.provenance, snapshot, require_excerpt=True
            )
            if not grounded_refs:
                dropped_ungrounded += 1
                continue
            if len(abilities) >= 40:
                continue
            abilities.append(
                AbilitySignal(
                    skill=ab.skill,
                    evidence_level=ab.evidence_level,
                    provenance=grounded_refs[:4],
                )
            )
            supplemental_accepted += 1

        # 6. Ground and merge supplemental conflicts
        for conf in validated_supplemental.proposed_conflicts:
            grounded_refs = _filter_grounded_provenance(
                conf.provenance, snapshot, require_excerpt=True
            )
            if not grounded_refs:
                dropped_ungrounded += 1
                continue
            c_key = (conf.kind, _normalise(conf.topic))
            if c_key in seen_conflicts or len(conflicts) >= 10:
                continue
            seen_conflicts.add(c_key)
            conflicts.append(
                ProfileConflict(
                    conflict_id=conf.conflict_id,
                    kind=conf.kind,
                    topic=conf.topic,
                    summary=conf.summary,
                    clarification_question=conf.clarification_question,
                    provenance=grounded_refs[:6],
                )
            )
            supplemental_accepted += 1

        if supplemental_accepted > 0 and validated_supplemental.provider_name not in provider_sources:
            provider_sources.append(validated_supplemental.provider_name)

    # Deterministic cross-check: explicit interest vs. validated field-level rejection
    field_rejections_by_norm = {
        _normalise(r.canonical_theme or r.target): r
        for r in rejections
        if r.scope == "field"
    }
    for exp in explicit_interests:
        exp_key = _normalise(exp.canonical_theme or exp.topic)
        if exp_key in field_rejections_by_norm:
            c_key = ("explicit_interest_vs_rejection", exp_key)
            if c_key not in seen_conflicts and len(conflicts) < 10:
                seen_conflicts.add(c_key)
                rej_sig = field_rejections_by_norm[exp_key]
                conflicts.append(
                    ProfileConflict(
                        conflict_id=f"explicit-interest-conflict:{exp_key}",
                        kind="explicit_interest_vs_rejection",
                        topic=exp.canonical_theme or exp.topic,
                        summary=(
                            f"{exp.topic} was selected in your explicit interests while written notes "
                            "explicitly rejected related concepts."
                        ),
                        clarification_question=(
                            f"You selected {exp.topic} in your interests while also rejecting related "
                            "concepts in your notes — should we avoid it or explore a specific angle?"
                        ),
                        provenance=(exp.provenance[:1] + rej_sig.provenance[:2])[:6],
                    )
                )

    revision = ProfileRevisionMeta(
        revision_id=uuid.uuid4().hex,
        base_schema_version=PROFILE_SCHEMA_VERSION,
        created_at=datetime.now(timezone.utc).isoformat(),
        provider_sources=provider_sources[:8],
        has_pending_conflicts=bool(conflicts),
    )

    profile = StructuredStudentProfile(
        schema_version=PROFILE_SCHEMA_VERSION,
        revision=revision,
        explicit_interests=explicit_interests,
        inferred_interests=inferred_interests[:16],
        rejections=rejections[:16],
        conditional_willingness=conditional_willingness[:16],
        goals=goals[:20],
        abilities=abilities[:40],
        constraints=constraints,
        conflicts=conflicts[:10],
        positive_text_by_field=positive_text_by_field,
    )

    return ProfileMergeResult(
        profile=profile,
        supplemental_accepted_count=supplemental_accepted,
        dropped_ungrounded_count=dropped_ungrounded,
        rejected_proposal_reason=rejected_proposal_reason,
    )
