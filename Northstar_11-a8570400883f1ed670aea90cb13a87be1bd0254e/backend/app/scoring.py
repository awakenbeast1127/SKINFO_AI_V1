from __future__ import annotations

import re
from typing import Any

from app.discovery_signals import (
    GENERIC_CONTEXT_STOPWORDS,
    _LEXICON_BY_THEME,
    analyze_profile_language,
    build_adapted_experiment,
    build_rejected_contrast_experiment,
    extract_positive_text_for_overlap,
    format_rejected_theme_summary,
)

_CANONICAL_THEMES_BY_NORM: dict[str, str] = {
    theme.casefold(): theme for theme in _LEXICON_BY_THEME
}

_BROAD_EXPLORATORY_GOALS = frozenset({"explore possibilities"})

_EMPTY_PROFILE_PHRASES = {
    "none",
    "none yet",
    "nothing",
    "nothing yet",
    "n/a",
    "na",
    "no experience",
    "not yet",
}
_SKILL_FILLER_WORDS = {
    "basic",
    "basics",
    "intro",
    "introduction",
    "logic",
    "tools",
    "tool",
    "skills",
    "skill",
    "a",
    "an",
    "and",
    "of",
    "the",
    "for",
    "with",
    "using",
}
_AMBIGUOUS_SINGLE_STEMS = {
    "automation",
    "content",
    "data",
    "design",
    "editing",
    "interviewing",
    "management",
    "offer",
    "planning",
    "pricing",
    "prototyping",
    "research",
    "scheduling",
    "scripting",
    "user",
    "video",
    "writing",
}
_STOPWORDS = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "for",
    "from",
    "have",
    "i",
    "in",
    "into",
    "is",
    "it",
    "my",
    "of",
    "on",
    "or",
    "some",
    "that",
    "the",
    "to",
    "with",
}
_NEGATION_CUE_RE = re.compile(
    r"(?<![a-z0-9-])(?:no|not|never|without|lack|lacking|zero|don't|dont|haven't|havent|hasn't|hasnt|can't|cant|cannot)(?![a-z0-9-])",
    re.IGNORECASE,
)


def _normalise(value: Any) -> str:
    return str(value or "").strip().casefold()


def _as_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(x).strip() for x in value if str(x).strip()]
    if isinstance(value, str) and value.strip():
        return [x.strip() for x in value.split(",") if x.strip()]
    return []


def _split_experience_clauses(value: Any) -> list[str]:
    raw_items = value if isinstance(value, list) else ([value] if isinstance(value, str) else [])
    clauses: list[str] = []
    for item in raw_items:
        for part in re.split(r"[,;\n.]+", str(item or "")):
            cleaned = part.strip()
            if cleaned and _normalise(cleaned) not in _EMPTY_PROFILE_PHRASES:
                clauses.append(cleaned)
    return clauses


def _dedupe_preserve(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        key = _normalise(item)
        if key and key not in seen:
            seen.add(key)
            result.append(item)
    return result


def _parse_weekly_hours(value: Any) -> int | None:
    if value in (None, ""):
        return None
    try:
        hours = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return hours if 1 <= hours <= 168 else None


def _stem_token(token: str) -> str:
    if len(token) >= 5 and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


def _extract_tokens(
    text: str,
    *,
    exclude_filler: bool = False,
    exclude_generic: bool = False,
) -> set[str]:
    words = re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)?", text.casefold())
    ignored = set(_STOPWORDS)
    if exclude_filler:
        ignored |= _SKILL_FILLER_WORDS
    if exclude_generic:
        ignored |= GENERIC_CONTEXT_STOPWORDS
    return {_stem_token(w) for w in words if len(w) >= 2 and w not in ignored}


def _entry_matches_skill(skill: str, entry: str) -> bool:
    norm_skill = _normalise(skill)
    norm_entry = _normalise(entry)
    if not norm_skill or not norm_entry or _NEGATION_CUE_RE.search(norm_entry):
        return False
    if norm_entry == norm_skill:
        return True
    if re.search(r"(?<![a-z0-9])" + re.escape(norm_skill) + r"(?![a-z0-9])", norm_entry):
        return True

    skill_stems = _extract_tokens(norm_skill, exclude_filler=True)
    if not skill_stems:
        return False
    entry_stems = _extract_tokens(norm_entry, exclude_filler=False)
    if len(skill_stems) >= 2:
        return skill_stems.issubset(entry_stems)

    single_stem = next(iter(skill_stems))
    return single_stem not in _AMBIGUOUS_SINGLE_STEMS and single_stem in entry_stems


def _skill_matches_experience(skill: str, entries: list[str]) -> bool:
    return any(_entry_matches_skill(skill, entry) for entry in entries)


def _profile_signals(profile: Any) -> dict[str, Any]:
    data = profile.model_dump() if hasattr(profile, "model_dump") else (profile or {})
    meaningful_entries = (
        _split_experience_clauses(data.get("technicalSkills"))
        + _split_experience_clauses(data.get("softSkills"))
        + _split_experience_clauses(data.get("projects"))
        + _split_experience_clauses(data.get("achievements"))
    )
    explicit_interests = _dedupe_preserve(
        _as_list(data.get("interests")) + _as_list(data.get("customInterests"))
    )
    discovery_prompt = str(data.get("discoveryPrompt") or "").strip()
    industries = str(data.get("industries") or "").strip()
    activities = str(data.get("activities") or "").strip()
    goal_other = str(data.get("goalOther") or "").strip()
    short_term_goals = str(data.get("shortTermGoals") or "").strip()
    long_term_goals = str(data.get("longTermGoals") or "").strip()
    goals = _dedupe_preserve(_as_list(data.get("goalTypes")) + ([goal_other] if goal_other else []))
    lang = analyze_profile_language(
        explicit_interests=explicit_interests,
        discovery_prompt=discovery_prompt,
        industries=industries,
        activities=activities,
        short_term_goals=short_term_goals,
        long_term_goals=long_term_goals,
        goal_other=goal_other,
    )
    inferred_themes = lang.inferred_themes

    # Precompute positive, cross-field-filtered token sets once per request to avoid
    # redundant NLP parsing and prevent rejected concepts from leaking across fields.
    positive_ind_act = " ".join(
        part
        for part in (
            lang.positive_text_by_field.get("industries", ""),
            lang.positive_text_by_field.get("activities", ""),
        )
        if part
    )
    positive_prompt = lang.positive_text_by_field.get("discoveryPrompt", "")
    positive_goal_other = lang.positive_text_by_field.get("goalOther", "")
    positive_written_goals = " ".join(
        part
        for part in (
            lang.positive_text_by_field.get("shortTermGoals", ""),
            lang.positive_text_by_field.get("longTermGoals", ""),
        )
        if part
    )

    sorted_rejected_themes = sorted(lang.rejected_themes)
    rejected_theme_details = [
        format_rejected_theme_summary(
            theme_name,
            scope="field",
            matched_cues=lang.rejected_cues_by_theme.get(theme_name, ()),
        )
        for theme_name in sorted_rejected_themes
    ][:16]

    rejected_norm_set = {_normalise(theme) for theme in sorted_rejected_themes}
    profile_conflicts: list[dict[str, Any]] = []
    seen_conflict_keys: set[tuple[str, str]] = set()
    for theme_name in sorted(lang.conflicted_written_goal_themes):
        c_key = ("written_goal_vs_rejection", _normalise(theme_name))
        if c_key in seen_conflict_keys or len(profile_conflicts) >= 10:
            continue
        seen_conflict_keys.add(c_key)
        profile_conflicts.append(
            {
                "conflictId": f"written-goal-conflict:{theme_name.casefold()}",
                "kind": "written_goal_vs_rejection",
                "topic": theme_name,
                "summary": (
                    f"Written goals referenced {theme_name} while another part of the profile "
                    "explicitly rejected related concepts."
                ),
                "clarificationQuestion": (
                    f"Your written goals and rejection notes conflict around {theme_name} — "
                    "would you prefer to avoid it completely or explore a specific angle?"
                ),
            }
        )
    for exp_topic in explicit_interests:
        canonical_topic = _CANONICAL_THEMES_BY_NORM.get(_normalise(exp_topic)) or exp_topic
        exp_key = _normalise(canonical_topic)
        if exp_key in rejected_norm_set:
            c_key = ("explicit_interest_vs_rejection", exp_key)
            if c_key in seen_conflict_keys or len(profile_conflicts) >= 10:
                continue
            seen_conflict_keys.add(c_key)
            profile_conflicts.append(
                {
                    "conflictId": f"explicit-interest-conflict:{exp_key}",
                    "kind": "explicit_interest_vs_rejection",
                    "topic": canonical_topic,
                    "summary": (
                        f"{exp_topic} was selected in your explicit interests while written notes "
                        "explicitly rejected related concepts."
                    ),
                    "clarificationQuestion": (
                        f"You selected {exp_topic} in your interests while also rejecting related "
                        "concepts in your notes — should we avoid it or explore a specific angle?"
                    ),
                }
            )

    return {
        "interests": explicit_interests,
        "inferred_themes": inferred_themes,
        "inferred_theme_names": [entry["theme"] for entry in inferred_themes],
        "rejected_themes": sorted_rejected_themes,
        "rejected_theme_details": rejected_theme_details,
        "profile_conflicts": profile_conflicts,
        "conflicted_written_goal_themes": sorted(lang.conflicted_written_goal_themes),
        "discovery_prompt": discovery_prompt,
        "goals": goals,
        "goal_other": goal_other,
        "industries": industries,
        "activities": activities,
        "technical_skills": _as_list(data.get("technicalSkills")),
        "soft_skills": _as_list(data.get("softSkills")),
        "experience": _as_list(data.get("projects")) + _as_list(data.get("achievements")),
        "meaningful_skill_entries": meaningful_entries,
        "short_term_goals": short_term_goals,
        "long_term_goals": long_term_goals,
        "weekly_hours": _parse_weekly_hours(data.get("weeklyHours")),
        "equipment": _normalise(data.get("equipment")),
        "budget": _normalise(data.get("budget")),
        "limitations": str(data.get("limitations") or "").strip(),
        "_rejected_themes_norm": rejected_norm_set,
        "_conflicted_written_goal_themes_norm": {
            _normalise(theme) for theme in lang.conflicted_written_goal_themes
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


def _evaluate_resource_compatibility(signals: dict[str, Any], item: dict[str, Any]) -> tuple[dict[str, Any], list[str], list[str]]:
    equipment = signals["equipment"]
    budget = signals["budget"]
    resource_profile = item.get("resourceProfile") if isinstance(item.get("resourceProfile"), dict) else {}
    requires_computer = bool(resource_profile.get("requiresComputer", True))

    valid_equipment = equipment in {"full", "limited", "phone", "none"}
    valid_budget = budget in {"none", "some", "tight"}

    if not valid_equipment and not valid_budget:
        return (
            {"score": 0, "max": 0, "status": "not_provided", "detail": "Equipment and budget were not provided, so resource compatibility was not scored."},
            [],
            [],
        )

    score = 0
    max_score = 0
    notes: list[str] = []
    next_steps: list[str] = []
    status = "compatible"

    if valid_equipment:
        max_score += 6
        if equipment == "full":
            score += 6
            notes.append("Computer and reliable internet support full hands-on exploration.")
        elif equipment == "limited":
            score += 4
            status = "adaptable"
            notes.append("Unreliable internet may slow cloud workflows; offline-friendly drafts help.")
            next_steps.append("Download or save key guides offline so intermittent internet does not block progress.")
        elif equipment == "phone":
            score += 2 if requires_computer else 5
            status = "constrained" if requires_computer else "adaptable"
            notes.append("Device constraint: phone-only access limits desktop building, even if your interests match.")
            if requires_computer:
                next_steps.append("Start with mobile-friendly reading, note-taking, and user interviews while arranging library/campus computer access for hands-on steps.")
            else:
                next_steps.append("Start with mobile-friendly notes and peer conversations — no desktop computer is required to test this direction.")
        elif equipment == "none":
            score += 1
            status = "constrained"
            notes.append("Device constraint: no reliable device access right now; focus on offline reflection and local access options.")
            next_steps.append("Identify a school, library, or community computer you can use for 1-2 sessions before committing to tool setup.")

    if valid_budget:
        max_score += 4
        if budget == "none":
            score += 4
            if not valid_equipment:
                notes.append("Budget flexibility supports paid or free exploration paths.")
        elif budget == "some":
            score += 4
            notes.append("Modest budget fits low-cost or free entry tools.")
        elif budget == "tight":
            score += 3
            if status == "compatible":
                status = "adaptable"
            notes.append("Tight budget: prioritize free tiers, open resources, and zero-cost experiments.")
            next_steps.append("Use free tiers and open-source/community resources only; avoid paid subscriptions during initial validation.")

    return {"score": score, "max": max_score, "status": status, "detail": " ".join(notes)}, notes, next_steps


def _evaluate_time_feasibility(signals: dict[str, Any]) -> tuple[dict[str, Any], list[str], list[str]]:
    hours = signals["weekly_hours"]
    if hours is None:
        return (
            {"score": 0, "max": 0, "status": "not_provided", "detail": "Weekly hours were not provided, so time feasibility was not scored."},
            [],
            [],
        )
    if hours >= 8:
        return (
            {"score": 10, "max": 10, "status": "strong", "detail": f"{hours} hours/week gives comfortable room for learning and a weekly experiment."},
            [],
            [],
        )
    if hours >= 4:
        return (
            {"score": 7, "max": 10, "status": "moderate", "detail": f"{hours} hours/week is feasible with a focused single weekly milestone."},
            [f"At {hours} hours/week, keep experiments scoped to one small deliverable per week."],
            [f"Block two focused {max(1, hours // 2)}-hour sessions this week for one small experiment."],
        )
    return (
        {"score": 4, "max": 10, "status": "tight", "detail": f"Time constraint: {hours} hour(s)/week requires bite-sized steps and a longer runway."},
        [f"Time constraint: {hours} hour(s)/week is tight, so progress will be gradual even if the direction interests you."],
        [f"Break your first step into 20-30 minute micro-tasks that fit within {hours} hour(s)/week."],
    )


def _signal_stem_set(signals: dict[str, Any], cache_key: str, raw_text: str) -> set[str]:
    cached = signals.get(cache_key)
    if isinstance(cached, set):
        return cached
    positive = extract_positive_text_for_overlap(raw_text)
    return (
        _extract_tokens(positive, exclude_filler=True, exclude_generic=True)
        if positive
        else set()
    )


def _compute_match_provenance(
    item: dict[str, Any], signals: dict[str, Any]
) -> dict[str, list[str]]:
    """Compute per-direction signal provenance without mutating API response payloads."""
    interest_tags = _as_list(item.get("interestTags"))
    goal_tags = _as_list(item.get("goalTags"))
    interests = {_normalise(x) for x in signals["interests"]}
    goals = {_normalise(x) for x in signals["goals"]}
    rejected_norm = signals.get("_rejected_themes_norm")
    if not isinstance(rejected_norm, set):
        rejected_norm = {_normalise(t) for t in (signals.get("rejected_themes") or [])}
    conflicted_written_norm = signals.get("_conflicted_written_goal_themes_norm")
    if not isinstance(conflicted_written_norm, set):
        conflicted_written_norm = {
            _normalise(t) for t in (signals.get("conflicted_written_goal_themes") or [])
        }

    raw_matched_interests = [x for x in interest_tags if _normalise(x) in interests]
    conflicted_explicit = [x for x in raw_matched_interests if _normalise(x) in rejected_norm]
    matched_interests = [x for x in raw_matched_interests if _normalise(x) not in rejected_norm]

    primary_theme = interest_tags[0] if interest_tags else ""
    primary_theme_rejected = bool(primary_theme and _normalise(primary_theme) in rejected_norm)
    conflicted_written_goals = (
        [primary_theme]
        if primary_theme_rejected and _normalise(primary_theme) in conflicted_written_norm
        else []
    )
    raw_matched_goals = [x for x in goal_tags if _normalise(x) in goals]
    withheld_goal_tags = raw_matched_goals if primary_theme_rejected else []

    inferred_themes = signals.get("inferred_themes") or []
    inferred_by_norm = {_normalise(entry.get("theme")): entry for entry in inferred_themes}
    matched_inferred_themes = (
        []
        if primary_theme_rejected
        else [
            x
            for x in interest_tags
            if _normalise(x) in inferred_by_norm
            and _normalise(x) not in rejected_norm
            and x not in matched_interests
        ]
    )

    inferred_from_ind_act: list[str] = []
    inferred_from_prompt: list[str] = []
    inferred_from_goals: list[str] = []
    for theme_name in matched_inferred_themes:
        entry = inferred_by_norm.get(_normalise(theme_name), {})
        fields = set(entry.get("_sourceFields") or [])
        if fields & {"industries", "activities"}:
            inferred_from_ind_act.append(theme_name)
        if "discoveryPrompt" in fields:
            inferred_from_prompt.append(theme_name)
        if fields & {"goalOther", "shortTermGoals", "longTermGoals"}:
            inferred_from_goals.append(theme_name)

    item_text = f"{item.get('title', '')} {item.get('description', '')} {' '.join(interest_tags)}".casefold()
    item_stems = _extract_tokens(item_text, exclude_filler=True, exclude_generic=True)

    ind_act_stems = _signal_stem_set(
        signals,
        "_ind_act_stems",
        f"{signals.get('industries', '')} {signals.get('activities', '')}",
    )
    prompt_stems = _signal_stem_set(
        signals, "_prompt_stems", signals.get("discovery_prompt", "")
    )
    goal_other_stems = _signal_stem_set(
        signals, "_goal_other_stems", signals.get("goal_other", "")
    )
    written_goal_stems = _signal_stem_set(
        signals,
        "_written_goal_stems",
        f"{signals.get('short_term_goals', '')} {signals.get('long_term_goals', '')}",
    )

    return {
        "inferredThemes": matched_inferred_themes,
        "inferredFromIndustriesActivities": inferred_from_ind_act,
        "inferredFromPrompt": inferred_from_prompt,
        "inferredFromWrittenGoals": inferred_from_goals,
        "industryActivityOverlap": sorted(item_stems & ind_act_stems),
        "promptOverlap": sorted(item_stems & prompt_stems),
        "goalOtherOverlap": sorted(item_stems & goal_other_stems),
        "writtenGoalOverlap": sorted(item_stems & written_goal_stems),
        "rejectedPrimaryTheme": [primary_theme] if primary_theme_rejected else [],
        "conflictedExplicitInterests": conflicted_explicit,
        "conflictedWrittenGoalThemes": conflicted_written_goals,
        "withheldGoalTags": withheld_goal_tags,
    }


def score_opportunity_with_provenance(
    item: dict[str, Any], signals: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, list[str]]]:
    """Score one direction and return (public_scored_dict, internal_provenance)."""
    interest_tags, goal_tags, required = _as_list(item.get("interestTags")), _as_list(item.get("goalTags")), _as_list(item.get("skills"))
    interests, goals = {_normalise(x) for x in signals["interests"]}, {_normalise(x) for x in signals["goals"]}
    rejected_norm = signals.get("_rejected_themes_norm")
    if not isinstance(rejected_norm, set):
        rejected_norm = {_normalise(t) for t in (signals.get("rejected_themes") or [])}

    inferred_themes = signals.get("inferred_themes") or []
    inferred_by_norm = {_normalise(entry.get("theme")): entry for entry in inferred_themes}
    provenance = _compute_match_provenance(item, signals)

    conflicted_explicit = provenance["conflictedExplicitInterests"]
    conflicted_written_goals = provenance["conflictedWrittenGoalThemes"]
    rejected_primary_theme = provenance["rejectedPrimaryTheme"]
    withheld_goal_tags = provenance["withheldGoalTags"]

    # When a direction's primary theme is explicitly rejected, neither generic catalog
    # goal tags, secondary interest tags, inferred themes, nor cross-field token overlap
    # may restore positive directional alignment. Existing skills remain visible as
    # transferable abilities without restoring profile fit.
    direction_blocked_by_rejection = bool(rejected_primary_theme)

    matched_interests = (
        []
        if direction_blocked_by_rejection
        else [
            x
            for x in interest_tags
            if _normalise(x) in interests and _normalise(x) not in rejected_norm
        ]
    )
    matched_goals = (
        []
        if direction_blocked_by_rejection
        else [x for x in goal_tags if _normalise(x) in goals]
    )
    matched_inferred_themes = (
        [] if direction_blocked_by_rejection else provenance["inferredThemes"]
    )

    context_overlap = (
        []
        if direction_blocked_by_rejection
        else sorted(set(provenance["industryActivityOverlap"]) | set(provenance["promptOverlap"]))
    )
    goal_other_overlap = [] if direction_blocked_by_rejection else provenance["goalOtherOverlap"]
    written_goal_overlap = [] if direction_blocked_by_rejection else provenance["writtenGoalOverlap"]
    goal_text_overlap = sorted(set(goal_other_overlap) | set(written_goal_overlap))

    skill_entries = signals.get("meaningful_skill_entries") or []
    known = [x for x in required if _skill_matches_experience(x, skill_entries)]
    gaps = [x for x in required if x not in known]

    # 1. Interest alignment (0-35 when provided; profile-level denominator across all candidates)
    ind_act_stems = _signal_stem_set(
        signals,
        "_ind_act_stems",
        f"{signals.get('industries', '')} {signals.get('activities', '')}",
    )
    prompt_stems = _signal_stem_set(
        signals, "_prompt_stems", signals.get("discovery_prompt", "")
    )
    goal_other_stems = _signal_stem_set(
        signals, "_goal_other_stems", signals.get("goal_other", "")
    )
    written_goal_stems = _signal_stem_set(
        signals,
        "_written_goal_stems",
        f"{signals.get('short_term_goals', '')} {signals.get('long_term_goals', '')}",
    )

    has_interest_info = bool(interests or inferred_by_norm or ind_act_stems or prompt_stems)
    if not has_interest_info:
        interest_score, interest_max, interest_status = 0, 0, "not_provided"
    else:
        interest_max = 35
        interest_target = min(2, len(interest_tags)) if interest_tags else 0
        if interest_target > 0 and len(matched_interests) >= interest_target:
            interest_score = 35
        elif matched_interests:
            interest_score = min(
                35,
                len(matched_interests) * 18 + (5 if (context_overlap or matched_inferred_themes) else 0),
            )
        elif matched_inferred_themes:
            # Conservative cap for inferred natural-language themes: always below explicit matches.
            interest_score = min(16, 12 + (4 if len(matched_inferred_themes) >= 2 else 0))
        elif context_overlap:
            interest_score = 10
        else:
            interest_score = 0

        if matched_interests and interest_score >= 25:
            interest_status = "strong"
        elif interest_score >= 15:
            interest_status = "moderate"
        elif interest_score > 0:
            interest_status = "weak"
        else:
            interest_status = "not_matched"

    # 2. Goal alignment (0-25 when provided; profile-level denominator across all candidates)
    has_goal_info = bool(goals or goal_other_stems or written_goal_stems)
    if not has_goal_info:
        goal_score, goal_max, goal_status = 0, 0, "not_provided"
    else:
        goal_max = 25
        goal_target = min(2, len(goal_tags)) if goal_tags else 0
        only_broad_exploratory = bool(matched_goals) and all(
            _normalise(g) in _BROAD_EXPLORATORY_GOALS for g in matched_goals
        )
        if direction_blocked_by_rejection:
            goal_score = 0
        elif only_broad_exploratory:
            goal_score = min(10, 6 + (4 if goal_text_overlap else 0))
        elif goal_target > 0 and len(matched_goals) >= goal_target:
            goal_score = 25
        elif matched_goals:
            goal_score = min(25, len(matched_goals) * 13 + (5 if goal_text_overlap else 0))
        elif goal_other_overlap:
            goal_score = 10
        elif written_goal_overlap:
            goal_score = 8
        else:
            goal_score = 0

        goal_status = (
            "strong" if goal_score >= 25
            else "moderate" if goal_score >= 13
            else "weak" if goal_score > 0
            else "not_matched"
        )

    # 3. Existing skill alignment (0-20 when provided and skills exist)
    if not skill_entries:
        skill_score, skill_max, skill_status = 0, 0, "not_provided"
    elif required:
        skill_max = 20
        skill_score = min(20, round((len(known) / len(required)) * 20))
        skill_status = "strong" if skill_score >= 14 else "moderate" if skill_score >= 7 else "weak" if skill_score > 0 else "none_yet"
    else:
        skill_score, skill_max, skill_status = 0, 0, "not_applicable"

    # Execution feasibility (tracked separately from profile fit)
    resource_dim, resource_notes, resource_steps = _evaluate_resource_compatibility(signals, item)
    time_dim, time_notes, time_steps = _evaluate_time_feasibility(signals)

    # Profile fit normalization with strict profile-level denominator invariance:
    # - Denominator depends ONLY on which profile dimensions were provided, keeping scores
    #   comparable across all candidates for the same profile.
    # - Existing skill overlap is always reported in knownSkills and scoreBreakdown.skillAlignment,
    #   but only counts toward profile fitScore when substantive directional relevance exists
    #   (interest/theme/context match, concrete goal match, or written goal overlap).
    #   Neither an unrelated interest nor a bare broad exploratory goal ("Explore possibilities")
    #   can silently turn skill overlap into directional fit.
    only_broad_exploratory_match = bool(matched_goals) and all(
        _normalise(g) in _BROAD_EXPLORATORY_GOALS for g in matched_goals
    )
    has_substantive_goal_match = goal_score > 0 and not (
        only_broad_exploratory_match and not goal_text_overlap
    )
    has_substantive_directional_relevance = bool(
        interest_score > 0 or has_substantive_goal_match
    )
    skill_withheld_from_fit = bool(
        skill_score > 0 and not has_substantive_directional_relevance
    )

    alignment_dims = [
        ("interestAlignment", interest_score, interest_max, interest_status != "not_provided"),
        ("goalAlignment", goal_score, goal_max, goal_status != "not_provided"),
        ("skillAlignment", skill_score, skill_max, skill_status not in ("not_provided", "not_applicable")),
    ]
    if not has_interest_info and not has_goal_info:
        earned_alignment = 0
        effective_denominator = 0
        included_dims: list[str] = []
        excluded_dims = ["interestAlignment", "goalAlignment", "skillAlignment"]
        score = 0
        meta_explanation = (
            "Neither interests nor goals were provided, so profile fit is 0%. "
            "Resource compatibility and time feasibility are shown separately without creating an artificial match."
        )
    else:
        included = [d for d in alignment_dims if d[3] and d[2] > 0]
        included_dims = [d[0] for d in included]
        excluded_dims = [d[0] for d in alignment_dims if d not in included]
        effective_denominator = sum(d[2] for d in included)
        earned_alignment = sum(
            0 if (d[0] == "skillAlignment" and not has_substantive_directional_relevance) else d[1]
            for d in included
        )
        score = min(100, round((earned_alignment / effective_denominator) * 100)) if effective_denominator > 0 else 0
        if skill_withheld_from_fit:
            meta_explanation = (
                f"Profile fit ({score}%) uses the profile-level denominator ({effective_denominator} points). "
                f"Existing skill overlap ({skill_score}/{skill_max}) is shown transparently as transferable ability "
                "and withheld from profile fit because no interest or concrete goal matched this direction."
            )
        else:
            meta_explanation = (
                f"Profile fit ({score}%) is normalized over {effective_denominator} points from provided alignment dimensions "
                f"({', '.join(included_dims)}). Resource compatibility and time feasibility are scored separately."
            )

    strengths = list(matched_interests) + list(matched_goals)
    if known:
        strengths.append(f"Existing skills: {', '.join(known)}")
    if matched_inferred_themes:
        inferred_cues: list[str] = []
        for theme_name in matched_inferred_themes[:2]:
            entry = inferred_by_norm.get(_normalise(theme_name), {})
            inferred_cues.extend(entry.get("matchedCues") or [])
        cue_suffix = f" from '{', '.join(inferred_cues[:3])}'" if inferred_cues else ""
        strengths.append(
            f"Inferred exploratory theme ({', '.join(matched_inferred_themes[:2])}{cue_suffix}) — verify whether this fits you"
        )
    if context_overlap:
        strengths.append(f"Connects with your industries/notes ({', '.join(context_overlap[:3])})")
    if goal_text_overlap:
        strengths.append(f"Relates to your stated goals ({', '.join(goal_text_overlap[:3])})")

    title = str(item.get("title") or "This direction").strip()
    if direction_blocked_by_rejection:
        rejected_theme_label = rejected_primary_theme[0]
        has_rejection_conflict = bool(conflicted_explicit or conflicted_written_goals)
        adapted_experiment = build_rejected_contrast_experiment(
            item,
            signals,
            rejected_theme=rejected_theme_label,
            has_conflict=has_rejection_conflict,
            known_skills=known,
        )
        next_steps: list[str] = []
        if has_rejection_conflict:
            next_steps.append(
                f"Clarify the profile conflict around {rejected_theme_label} (update your interests, "
                "written goals, or discovery prompt to reflect whether you want to avoid it completely "
                "or only dislike one aspect)."
            )
        else:
            next_steps.append(
                f"Treat {title} strictly as a baseline contrast — you do not need to pursue "
                f"{rejected_theme_label} hands-on."
            )
        next_steps.append(
            f"Compare what feels unappealing about {rejected_theme_label} against the day-to-day work "
            "of your non-rejected directions to sharpen your personal filter."
        )
        if known:
            next_steps.append(
                f"Look at how your transferable skills ({', '.join(known[:3])}) could support one of "
                "your non-rejected directions instead."
            )
        elif not has_rejection_conflict:
            next_steps.append(
                "Focus your next hands-on experiment on a non-rejected direction that matches your "
                "curiosity or goals."
            )
    else:
        adapted_experiment = build_adapted_experiment(item, signals)

        next_steps = []
        catalog_steps = _as_list(item.get("nextExplorationSteps"))
        for step in catalog_steps[:2]:
            if step not in next_steps:
                next_steps.append(step)
        if gaps:
            gap_focus = ", ".join(gaps[:2])
            next_steps.append(
                f"Practice {gap_focus} through a small hands-on exercise tied to {title}."
            )
        for step in resource_steps + time_steps:
            if step not in next_steps:
                next_steps.append(step)
        if not next_steps:
            next_steps = ["Talk to someone working in this area and validate whether the day-to-day work interests you."]

    summary_parts: list[str] = []
    if direction_blocked_by_rejection:
        if conflicted_explicit:
            summary_parts.append(
                f"{title} shows conflicting profile signals because {', '.join(conflicted_explicit[:2])} "
                "was selected in your interests while your written notes explicitly rejected related concepts, "
                "so alignment was withheld."
            )
        elif conflicted_written_goals:
            summary_parts.append(
                f"{title} shows conflicting profile signals because your written goals referenced "
                f"{conflicted_written_goals[0]} while another part of your profile explicitly rejected related "
                "concepts, so alignment was withheld."
            )
        elif known:
            summary_parts.append(
                f"{title} overlaps with existing transferable skills ({', '.join(known[:2])}), but your "
                f"written notes explicitly rejected {rejected_primary_theme[0]}, so it is shown only as a "
                "contrasting baseline."
            )
        else:
            summary_parts.append(
                f"Your written notes explicitly rejected {rejected_primary_theme[0]}, which is central to "
                f"{title}, so positive alignment was withheld and it is shown only as a contrasting baseline."
            )
    elif matched_interests and known:
        summary_parts.append(
            f"{title} connects your explicit interest in {', '.join(matched_interests[:2])} "
            f"with existing skills ({', '.join(known[:2])})."
        )
    elif matched_interests:
        gap_note = f"; testing {', '.join(gaps[:2])} will help validate whether it suits you" if gaps else ""
        summary_parts.append(
            f"{title} aligns with your explicit interest in {', '.join(matched_interests[:2])}{gap_note}."
        )
    elif matched_inferred_themes:
        summary_parts.append(
            f"{title} surfaced from conservative exploratory cues ({', '.join(matched_inferred_themes[:2])}) "
            "inferred from your written notes — treat as a lead to verify, not a confirmed match."
        )
    elif context_overlap or goal_text_overlap:
        overlap_preview = ", ".join((context_overlap + goal_text_overlap)[:3])
        summary_parts.append(
            f"{title} shows partial overlap with specific wording in your notes or goals ({overlap_preview})."
        )
    elif matched_goals:
        if skill_withheld_from_fit and known:
            summary_parts.append(
                f"{title} supports your exploratory goal ({matched_goals[0]}) and overlaps with existing skills "
                f"({', '.join(known[:2])}), though no stated interest or concrete goal matched directly."
            )
        else:
            summary_parts.append(
                f"{title} supports your goal ({matched_goals[0]}) as a broader exploratory option outside your listed interests."
            )
    elif skill_withheld_from_fit and known:
        summary_parts.append(
            f"{title} overlaps with existing skills ({', '.join(known[:2])}), but shows no direct overlap with your "
            "stated interests or goals — treat this as a transferable-skill option rather than an interest match."
        )
    elif interests or goals or inferred_by_norm:
        summary_parts.append(
            f"{title} has limited direct overlap with your current profile signals and is shown as a contrasting baseline."
        )
    else:
        summary_parts.append("Provide interests, goals, or a short exploration note to score direction alignment.")

    has_positive_alignment = bool(matched_interests or matched_goals or matched_inferred_themes)
    if resource_dim["status"] == "constrained" and has_positive_alignment:
        summary_parts.append("Profile alignment is stronger than current device compatibility, so start with low-hardware steps.")
    elif time_dim["status"] == "tight" and has_positive_alignment:
        summary_parts.append("Profile alignment is solid, though your weekly hours suggest pacing this into small micro-steps.")

    caveats = [
        "This score is a transparent heuristic across provided alignment dimensions — not a validated prediction or live market-demand measure. Execution feasibility (resources and time) is evaluated separately."
    ]
    if conflicted_explicit:
        caveats.append(
            f"Conflicting profile signals: {', '.join(conflicted_explicit[:2])} appeared in your selected interests "
            "while your written notes explicitly rejected related concepts, so alignment was scored conservatively."
        )
    elif conflicted_written_goals:
        caveats.append(
            f"Conflicting profile signals: your written goals referenced {conflicted_written_goals[0]} "
            "while another part of your profile explicitly rejected related concepts, so alignment was scored conservatively."
        )
    elif direction_blocked_by_rejection:
        caveats.append(
            f"Your written notes explicitly rejected {rejected_primary_theme[0]}, which is central to this direction, "
            "so positive alignment was withheld."
        )
    if matched_inferred_themes and not matched_interests:
        caveats.append(
            "Natural-language themes were inferred conservatively from your wording and should be treated as exploratory cues rather than confirmed preferences."
        )
    caveats.extend(resource_notes + time_notes)
    if signals["limitations"]:
        caveats.append("Remember to factor in your noted personal considerations when choosing your weekly pace.")

    interest_detail_parts: list[str] = []
    if has_interest_info:
        if matched_interests:
            interest_detail_parts.append(f"Matched {len(matched_interests)} explicit interest tag(s)")
        elif matched_inferred_themes:
            interest_detail_parts.append(
                f"Inferred {len(matched_inferred_themes)} exploratory theme(s) from written notes ({', '.join(matched_inferred_themes[:2])})"
            )
        else:
            interest_detail_parts.append("Matched 0 explicit interest tag(s)")
        if context_overlap:
            interest_detail_parts.append(f"plus context ({', '.join(context_overlap[:3])})")
        interest_detail = " ".join(interest_detail_parts) + "."
    else:
        interest_detail = "Interests and exploration notes were not provided; excluded from profile-fit denominator."

    if has_goal_info:
        if direction_blocked_by_rejection and withheld_goal_tags:
            goal_detail = (
                f"Withheld generic goal tag alignment ({', '.join(withheld_goal_tags[:3])}) "
                f"because your written notes explicitly rejected {rejected_primary_theme[0]}."
            )
        elif direction_blocked_by_rejection and conflicted_written_goals:
            goal_detail = (
                f"Written goal signals conflicted with your explicit rejection of {conflicted_written_goals[0]}, "
                "so goal alignment was scored conservatively (0)."
            )
        else:
            goal_detail = f"Matched {len(matched_goals)} goal tag(s)"
            if goal_text_overlap:
                goal_detail += f" plus stated goals ({', '.join(goal_text_overlap[:3])})"
            goal_detail += "."
    else:
        goal_detail = "Goals were not provided; excluded from profile-fit denominator."

    result = dict(item)
    result.update({
        "fitScore": score,
        "matchedInterests": matched_interests,
        "matchedGoals": matched_goals,
        "knownSkills": known,
        "skillGaps": gaps,
        "adaptedExperiment": adapted_experiment,
        "isRejectedContrast": direction_blocked_by_rejection,
        "hasProfileConflict": bool(conflicted_explicit or conflicted_written_goals),
        "scoringMeta": {
            "profileFitScore": score,
            "earnedAlignmentPoints": earned_alignment,
            "effectiveDenominator": effective_denominator,
            "includedDimensions": included_dims,
            "excludedDimensions": excluded_dims,
            "executionFeasibilitySeparate": True,
            "explanation": meta_explanation,
        },
        "scoreBreakdown": {
            "interestAlignment": {
                "score": interest_score,
                "max": interest_max,
                "status": interest_status,
                "includedInProfileFit": "interestAlignment" in included_dims,
                "detail": interest_detail,
            },
            "goalAlignment": {
                "score": goal_score,
                "max": goal_max,
                "status": goal_status,
                "includedInProfileFit": "goalAlignment" in included_dims,
                "detail": goal_detail,
            },
            "skillAlignment": {
                "score": skill_score,
                "max": skill_max,
                "status": skill_status,
                "includedInProfileFit": (
                    "skillAlignment" in included_dims and has_substantive_directional_relevance
                ),
                "detail": (
                    f"Matched {len(known)} of {len(required)} listed skill(s); shown as existing ability only and withheld from profile fit because no interest or concrete goal matched."
                    if skill_withheld_from_fit
                    else (
                        f"Matched {len(known)} of {len(required)} listed skill(s)."
                        if skill_entries
                        else "No existing skills provided yet; excluded from profile-fit denominator."
                    )
                ),
            },
            "resourceCompatibility": resource_dim,
            "timeFeasibility": time_dim,
        },
        "analysis": {
            "summary": " ".join(summary_parts),
            "strengths": strengths,
            "nextSteps": next_steps[:5],
            "caveat": " ".join(caveats),
        },
    })
    return result, provenance


def _score_opportunity(item: dict[str, Any], signals: dict[str, Any]) -> dict[str, Any]:
    scored, _ = score_opportunity_with_provenance(item, signals)
    return scored
