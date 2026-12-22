from __future__ import annotations

from typing import Any

from app.discovery_signals import format_rejected_theme_summary
from app.intelligence.contracts import StudentInputSnapshot
from app.intelligence.profile_model import StructuredStudentProfile
from app.scoring import (
    _dedupe_preserve,
    _extract_tokens,
    _normalise,
    _split_experience_clauses,
)

_SCORING_ELIGIBLE_CONFIDENCE: frozenset[str] = frozenset({"high", "medium"})


def project_profile_to_scoring_signals(
    profile: StructuredStudentProfile,
    snapshot: StudentInputSnapshot,
) -> dict[str, Any]:
    """Project a Layer 4-validated StructuredStudentProfile into scoring.py's signal dict.

    Enforces the epistemic priority policy without inventing numerical weights:
    - Explicit student-confirmed interests flow into `interests`.
    - Only high/medium-confidence validated inferred interests (with a canonical baseline
      theme) flow into `inferred_themes` (capped conservatively in scoring.py).
    - Low-confidence inferences, plain beginner gaps, uncertainty, and conditional
      willingness do NOT receive direct profile-fit points.
    - Only validated scope='field' rejections flow into `rejected_themes`; scope='activity'
      rejections remain in StructuredStudentProfile without claiming runtime activity-level
      scoring enforcement before M6 catalog activityFacets exist.
    """
    explicit_interests = [sig.topic for sig in profile.explicit_interests]

    field_rejected_themes = sorted(
        {
            r.canonical_theme
            for r in profile.rejections
            if r.scope == "field" and r.canonical_theme
        }
    )
    field_rejected_norm = {_normalise(t) for t in field_rejected_themes}

    rejected_theme_details: list[dict[str, Any]] = []
    seen_rejected_keys: set[tuple[str, str]] = set()
    for rej in profile.rejections:
        theme_label = (
            (rej.canonical_theme or rej.target)
            if rej.scope == "field"
            else rej.target
        )
        key = (_normalise(theme_label), rej.scope)
        if not theme_label or key in seen_rejected_keys or len(rejected_theme_details) >= 16:
            continue
        seen_rejected_keys.add(key)

        rej_cues: list[str] = []
        seen_rej_cues: set[str] = set()
        for ref in rej.provenance:
            cues_src = ref.matched_evidence or (
                [ref.evidence_excerpt] if ref.evidence_excerpt else []
            )
            for cue in cues_src:
                cue_cf = cue.casefold()
                if cue_cf not in seen_rej_cues and len(rej_cues) < 4:
                    seen_rej_cues.add(cue_cf)
                    rej_cues.append(cue)

        rejected_theme_details.append(
            format_rejected_theme_summary(
                theme_label,
                scope=rej.scope,
                matched_cues=rej_cues,
            )
        )

    profile_conflicts: list[dict[str, Any]] = [
        {
            "conflictId": c.conflict_id,
            "kind": c.kind,
            "topic": c.topic,
            "summary": c.summary,
            "clarificationQuestion": c.clarification_question,
        }
        for c in profile.conflicts[:10]
    ]

    inferred_themes: list[dict[str, Any]] = []
    seen_inferred_norm: set[str] = set()
    for sig in profile.inferred_interests:
        if sig.confidence not in _SCORING_ELIGIBLE_CONFIDENCE:
            continue
        theme_name = sig.canonical_theme
        if not theme_name:
            continue
        norm_theme = _normalise(theme_name)
        if norm_theme in field_rejected_norm or norm_theme in seen_inferred_norm:
            continue
        seen_inferred_norm.add(norm_theme)

        source_fields: list[str] = []
        matched_cues: list[str] = []
        seen_cues: set[str] = set()
        for ref in sig.provenance:
            if ref.source_field not in source_fields:
                source_fields.append(ref.source_field)
            cues_src = ref.matched_evidence or ([ref.evidence_excerpt] if ref.evidence_excerpt else [])
            for cue in cues_src:
                cue_cf = cue.casefold()
                if cue_cf not in seen_cues and len(matched_cues) < 4:
                    seen_cues.add(cue_cf)
                    matched_cues.append(cue)

        cue_preview = ", ".join(f"'{c}'" for c in matched_cues[:3])
        note = (
            f"Inferred from your wording ({cue_preview}) — "
            "exploratory cue only, not a confirmed interest."
            if cue_preview
            else "Inferred conservatively from your wording — exploratory cue only, not a confirmed interest."
        )
        inferred_themes.append(
            {
                "theme": theme_name,
                "source": "inferred_natural_language",
                "matchedCues": matched_cues[:4],
                "note": note,
                "_sourceFields": source_fields,
            }
        )

    conflicted_written_goal_themes = sorted(
        {
            c.topic
            for c in profile.conflicts
            if c.kind == "written_goal_vs_rejection"
        }
    )

    meaningful_entries = (
        _split_experience_clauses(
            list(snapshot.raw_technical_skills)
            if isinstance(snapshot.raw_technical_skills, tuple)
            else snapshot.raw_technical_skills
        )
        + _split_experience_clauses(
            list(snapshot.raw_soft_skills)
            if isinstance(snapshot.raw_soft_skills, tuple)
            else snapshot.raw_soft_skills
        )
        + _split_experience_clauses(
            list(snapshot.raw_projects)
            if isinstance(snapshot.raw_projects, tuple)
            else snapshot.raw_projects
        )
        + _split_experience_clauses(
            list(snapshot.raw_achievements)
            if isinstance(snapshot.raw_achievements, tuple)
            else snapshot.raw_achievements
        )
    )

    goals = _dedupe_preserve(
        list(snapshot.goal_types) + ([snapshot.goal_other] if snapshot.goal_other else [])
    )

    pos_map = profile.positive_text_by_field or {}
    positive_ind_act = " ".join(
        part for part in (pos_map.get("industries", ""), pos_map.get("activities", "")) if part
    )
    positive_prompt = pos_map.get("discoveryPrompt", "")
    positive_goal_other = pos_map.get("goalOther", "")
    positive_written_goals = " ".join(
        part
        for part in (pos_map.get("shortTermGoals", ""), pos_map.get("longTermGoals", ""))
        if part
    )

    return {
        "interests": explicit_interests,
        "inferred_themes": inferred_themes[:12],
        "inferred_theme_names": [entry["theme"] for entry in inferred_themes[:12]],
        "rejected_themes": field_rejected_themes,
        "rejected_theme_details": rejected_theme_details,
        "profile_conflicts": profile_conflicts,
        "conflicted_written_goal_themes": conflicted_written_goal_themes,
        "discovery_prompt": snapshot.discovery_prompt,
        "goals": goals,
        "goal_other": snapshot.goal_other,
        "industries": snapshot.industries,
        "activities": snapshot.activities,
        "technical_skills": list(snapshot.technical_skills),
        "soft_skills": list(snapshot.soft_skills),
        "experience": list(snapshot.projects) + list(snapshot.achievements),
        "meaningful_skill_entries": meaningful_entries,
        "short_term_goals": snapshot.short_term_goals,
        "long_term_goals": snapshot.long_term_goals,
        "weekly_hours": profile.constraints.weekly_hours,
        "equipment": profile.constraints.equipment,
        "budget": profile.constraints.budget,
        "limitations": profile.constraints.limitations,
        "_rejected_themes_norm": field_rejected_norm,
        "_conflicted_written_goal_themes_norm": {
            _normalise(t) for t in conflicted_written_goal_themes
        },
        "_ind_act_stems": (
            _extract_tokens(positive_ind_act, exclude_filler=True, exclude_generic=True)
            if positive_ind_act
            else set()
        ),
        "_prompt_stems": (
            _extract_tokens(positive_prompt, exclude_filler=True, exclude_generic=True)
            if positive_prompt
            else set()
        ),
        "_goal_other_stems": (
            _extract_tokens(positive_goal_other, exclude_filler=True, exclude_generic=True)
            if positive_goal_other
            else set()
        ),
        "_written_goal_stems": (
            _extract_tokens(positive_written_goals, exclude_filler=True, exclude_generic=True)
            if positive_written_goals
            else set()
        ),
    }
