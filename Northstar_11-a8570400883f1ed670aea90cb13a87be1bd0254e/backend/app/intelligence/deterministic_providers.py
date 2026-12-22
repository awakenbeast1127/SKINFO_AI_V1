from __future__ import annotations

import re

from app.discovery_signals import (
    _COMPILED_CONCEPT_LEXICON,
    analyze_profile_language,
)
from app.intelligence.contracts import (
    PROVIDER_CONTRACT_VERSION,
    StudentInputSnapshot,
    UnderstandingProposal,
)
from app.intelligence.profile_model import (
    AbilitySignal,
    ConditionalWillingnessSignal,
    InterestSignal,
    ProfileConflict,
    ProvenanceRef,
    RejectionSignal,
    SourceFieldName,
)

_COMPILED_BY_THEME: dict[str, tuple[tuple[str, re.Pattern[str]], ...]] = dict(
    _COMPILED_CONCEPT_LEXICON
)

_VALID_NL_FIELDS: frozenset[str] = frozenset(
    {
        "discoveryPrompt",
        "industries",
        "activities",
        "shortTermGoals",
        "longTermGoals",
        "goalOther",
    }
)


def _locate_theme_excerpt(
    raw_text: str,
    theme_name: str,
    preferred_cues: list[str] | tuple[str, ...] = (),
) -> tuple[str, int | None, int | None, list[str]]:
    """Find a verbatim excerpt and exact character span for a theme inside raw_text."""
    if not raw_text:
        return "", None, None, []

    compiled = _COMPILED_BY_THEME.get(theme_name, ())
    preferred_cf = {c.casefold() for c in preferred_cues}

    matched_cues: list[str] = []
    first_match: re.Match[str] | None = None

    # Check preferred cues first so excerpts align with the reported cue order
    ordered_patterns = [
        (cue, pat) for cue, pat in compiled if cue.casefold() in preferred_cf
    ] + [(cue, pat) for cue, pat in compiled if cue.casefold() not in preferred_cf]

    for cue, pattern in ordered_patterns:
        match = pattern.search(raw_text)
        if match is not None:
            if first_match is None:
                first_match = match
            if cue not in matched_cues and len(matched_cues) < 4:
                matched_cues.append(cue)

    if first_match is not None:
        return (
            raw_text[first_match.start() : first_match.end()],
            first_match.start(),
            first_match.end(),
            matched_cues,
        )

    # Fallback: bounded verbatim prefix of the field when clause text matched via normalization
    excerpt = raw_text[:120].strip()
    if not excerpt:
        return "", None, None, matched_cues
    start = raw_text.find(excerpt)
    return excerpt, start, start + len(excerpt), matched_cues


def _locate_clause_excerpt(raw_text: str, clause_text: str) -> tuple[str, int | None, int | None]:
    """Locate a verbatim excerpt and span for a parsed clause inside raw_text."""
    cleaned = clause_text.strip()
    if not raw_text or not cleaned:
        return "", None, None
    idx = raw_text.casefold().find(cleaned.casefold())
    if idx != -1:
        end = min(len(raw_text), idx + min(len(cleaned), 200))
        return raw_text[idx:end], idx, end
    excerpt = raw_text[: min(len(raw_text), 120)].strip()
    if not excerpt:
        return "", None, None
    start = raw_text.find(excerpt)
    return excerpt, start, start + len(excerpt)


def _locate_negative_clause_excerpt(
    raw_text: str,
    clause_texts: list[str],
    theme_name: str,
    allowed_cues: list[str],
) -> tuple[str, int | None, int | None]:
    """Locate a verbatim excerpt and span for rejected cues strictly within negative clauses."""
    if not raw_text:
        return "", None, None

    compiled = _COMPILED_BY_THEME.get(theme_name, ())
    allowed_cf = {c.casefold() for c in allowed_cues}
    cue_patterns = [
        (cue, pat) for cue, pat in compiled if cue.casefold() in allowed_cf
    ]

    raw_cf = raw_text.casefold()
    for clause_text in clause_texts:
        cleaned = clause_text.strip()
        if not cleaned:
            continue
        clause_start = raw_cf.find(cleaned.casefold())
        if clause_start == -1:
            continue
        clause_slice = raw_text[clause_start : clause_start + len(cleaned)]
        for _, pattern in cue_patterns:
            match = pattern.search(clause_slice)
            if match is not None:
                abs_start = clause_start + match.start()
                abs_end = clause_start + match.end()
                return raw_text[abs_start:abs_end], abs_start, abs_end

    # Fallback: search raw_text using only the negative-clause cues (never positive-clause cues)
    for _, pattern in cue_patterns:
        match = pattern.search(raw_text)
        if match is not None:
            return (
                raw_text[match.start() : match.end()],
                match.start(),
                match.end(),
            )

    excerpt, start, end, _ = _locate_theme_excerpt(raw_text, theme_name, allowed_cues)
    return excerpt, start, end


class DeterministicUnderstandingProvider:
    """Non-replaceable M4.1 deterministic Layer 2 baseline provider.

    Wraps analyze_profile_language() directly without duplicating clause parsing
    or concept lexicons, emitting a verifiable UnderstandingProposal delta.
    """

    name: str = "deterministic_m41"
    contract_version: str = PROVIDER_CONTRACT_VERSION

    async def understand(
        self,
        snapshot: StudentInputSnapshot,
    ) -> UnderstandingProposal:
        explicit_interests = list(snapshot.interests) + list(snapshot.custom_interests)
        lang = analyze_profile_language(
            explicit_interests=explicit_interests,
            discovery_prompt=snapshot.discovery_prompt,
            industries=snapshot.industries,
            activities=snapshot.activities,
            short_term_goals=snapshot.short_term_goals,
            long_term_goals=snapshot.long_term_goals,
            goal_other=snapshot.goal_other,
        )

        raw_by_field: dict[SourceFieldName, str] = {
            "discoveryPrompt": snapshot.discovery_prompt,
            "industries": snapshot.industries,
            "activities": snapshot.activities,
            "shortTermGoals": snapshot.short_term_goals,
            "longTermGoals": snapshot.long_term_goals,
            "goalOther": snapshot.goal_other,
        }

        proposed_inferred: list[InterestSignal] = []
        for entry in lang.inferred_themes:
            theme_name = str(entry["theme"])
            cues = list(entry.get("matchedCues") or [])
            source_fields = [
                f for f in (entry.get("_sourceFields") or []) if f in _VALID_NL_FIELDS
            ]
            prov_refs: list[ProvenanceRef] = []
            for field_name in source_fields[:6]:
                raw_text = raw_by_field.get(field_name, "")  # type: ignore[arg-type]
                excerpt, start, end, field_cues = _locate_theme_excerpt(
                    raw_text, theme_name, cues
                )
                if not excerpt:
                    continue
                prov_refs.append(
                    ProvenanceRef(
                        source_field=field_name,  # type: ignore[arg-type]
                        source_type="inferred_deterministic",
                        evidence_excerpt=excerpt,
                        span_start=start,
                        span_end=end,
                        matched_evidence=(cues if not prov_refs else (field_cues or cues))[:6],
                    )
                )
            if prov_refs:
                proposed_inferred.append(
                    InterestSignal(
                        topic=theme_name,
                        canonical_theme=theme_name,
                        confirmation="system_inferred",
                        confidence="medium",
                        provenance=prov_refs,
                    )
                )

        # Build verifiable provenance for deterministic field-level rejections
        neg_clauses = [c for c in lang.clauses if c.polarity == "negative"]
        proposed_rejections: list[RejectionSignal] = []
        for theme_name in sorted(lang.rejected_themes):
            compiled = _COMPILED_BY_THEME.get(theme_name, ())
            canonical_neg_cues = list(lang.rejected_cues_by_theme.get(theme_name, ()))
            neg_fields: list[SourceFieldName] = []
            neg_clauses_by_field: dict[SourceFieldName, list[str]] = {}
            neg_cues_by_field: dict[SourceFieldName, list[str]] = {}

            for cue, pattern in compiled:
                for clause in neg_clauses:
                    if clause.field_name not in _VALID_NL_FIELDS:
                        continue
                    if pattern.search(clause.text):
                        fname: SourceFieldName = clause.field_name  # type: ignore[assignment]
                        if fname not in neg_fields:
                            neg_fields.append(fname)
                        field_clauses = neg_clauses_by_field.setdefault(fname, [])
                        if clause.text not in field_clauses:
                            field_clauses.append(clause.text)
                        field_cues = neg_cues_by_field.setdefault(fname, [])
                        if cue not in field_cues and len(field_cues) < 4:
                            field_cues.append(cue)

            rej_provs: list[ProvenanceRef] = []
            for field_name in neg_fields[:6]:
                raw_text = raw_by_field.get(field_name, "")
                field_neg_cues = neg_cues_by_field.get(field_name) or canonical_neg_cues
                excerpt, start, end = _locate_negative_clause_excerpt(
                    raw_text,
                    neg_clauses_by_field.get(field_name, []),
                    theme_name,
                    field_neg_cues,
                )
                if not excerpt:
                    continue
                rej_provs.append(
                    ProvenanceRef(
                        source_field=field_name,
                        source_type="inferred_deterministic",
                        evidence_excerpt=excerpt,
                        span_start=start,
                        span_end=end,
                        matched_evidence=(
                            canonical_neg_cues if not rej_provs else field_neg_cues
                        )[:6],
                    )
                )
            if rej_provs:
                proposed_rejections.append(
                    RejectionSignal(
                        target=theme_name,
                        canonical_theme=theme_name,
                        scope="field",
                        strength="explicit_rejection",
                        provenance=rej_provs,
                    )
                )

        # Capture beginner_gap ability cues and uncertain clauses transparently (non-scoring)
        proposed_ability_cues: list[AbilitySignal] = []
        proposed_willingness: list[ConditionalWillingnessSignal] = []
        for clause in lang.clauses:
            if clause.field_name not in _VALID_NL_FIELDS:
                continue
            raw_text = raw_by_field.get(clause.field_name, "")  # type: ignore[arg-type]
            if clause.polarity == "beginner_gap" and len(proposed_ability_cues) < 20:
                excerpt, start, end = _locate_clause_excerpt(raw_text, clause.text)
                if excerpt:
                    topic_label = (clause.topic_tail or clause.text).strip()[:100]
                    proposed_ability_cues.append(
                        AbilitySignal(
                            skill=topic_label,
                            evidence_level="beginner_gap",
                            provenance=[
                                ProvenanceRef(
                                    source_field=clause.field_name,  # type: ignore[arg-type]
                                    source_type="inferred_deterministic",
                                    evidence_excerpt=excerpt,
                                    span_start=start,
                                    span_end=end,
                                    matched_evidence=[],
                                )
                            ],
                        )
                    )
            elif clause.polarity == "uncertain" and len(proposed_willingness) < 16:
                excerpt, start, end = _locate_clause_excerpt(raw_text, clause.text)
                if excerpt:
                    proposed_willingness.append(
                        ConditionalWillingnessSignal(
                            topic=clause.text.strip()[:100],
                            canonical_theme=None,
                            condition="Student expressed uncertainty in written notes.",
                            intent_kind="uncertain",
                            provenance=[
                                ProvenanceRef(
                                    source_field=clause.field_name,  # type: ignore[arg-type]
                                    source_type="inferred_deterministic",
                                    evidence_excerpt=excerpt,
                                    span_start=start,
                                    span_end=end,
                                    matched_evidence=[],
                                )
                            ],
                        )
                    )

        proposed_conflicts: list[ProfileConflict] = []
        for theme_name in sorted(lang.conflicted_written_goal_themes):
            conflict_provs = [
                p
                for r in proposed_rejections
                if r.canonical_theme == theme_name
                for p in r.provenance
            ][:4]
            proposed_conflicts.append(
                ProfileConflict(
                    conflict_id=f"written-goal-conflict:{theme_name.casefold()}",
                    kind="written_goal_vs_rejection",
                    topic=theme_name,
                    summary=(
                        f"Written goals referenced {theme_name} while another part of the profile "
                        "explicitly rejected related concepts."
                    ),
                    clarification_question=(
                        f"Your written goals and rejection notes conflict around {theme_name} — "
                        "would you prefer to avoid it completely or explore a specific angle?"
                    ),
                    provenance=conflict_provs,
                )
            )

        return UnderstandingProposal(
            contract_version=PROVIDER_CONTRACT_VERSION,
            provider_name=self.name,
            proposed_inferred_interests=proposed_inferred[:16],
            proposed_rejections=proposed_rejections[:16],
            proposed_conditional_willingness=proposed_willingness[:16],
            proposed_written_goals=[],
            proposed_ability_cues=proposed_ability_cues[:20],
            proposed_conflicts=proposed_conflicts[:10],
            positive_text_by_field=dict(lang.positive_text_by_field),
        )
