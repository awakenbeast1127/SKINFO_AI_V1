from __future__ import annotations

import re
from typing import Any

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


def _extract_tokens(text: str, *, exclude_filler: bool = False) -> set[str]:
    words = re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)?", text.casefold())
    ignored = _STOPWORDS | (_SKILL_FILLER_WORDS if exclude_filler else set())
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
    goal_other = str(data.get("goalOther") or "").strip()
    goals = _dedupe_preserve(_as_list(data.get("goalTypes")) + ([goal_other] if goal_other else []))
    return {
        "interests": _dedupe_preserve(_as_list(data.get("interests")) + _as_list(data.get("customInterests"))),
        "goals": goals,
        "goal_other": goal_other,
        "industries": str(data.get("industries") or "").strip(),
        "activities": str(data.get("activities") or "").strip(),
        "technical_skills": _as_list(data.get("technicalSkills")),
        "soft_skills": _as_list(data.get("softSkills")),
        "experience": _as_list(data.get("projects")) + _as_list(data.get("achievements")),
        "meaningful_skill_entries": meaningful_entries,
        "short_term_goals": str(data.get("shortTermGoals") or "").strip(),
        "long_term_goals": str(data.get("longTermGoals") or "").strip(),
        "weekly_hours": _parse_weekly_hours(data.get("weeklyHours")),
        "equipment": _normalise(data.get("equipment")),
        "budget": _normalise(data.get("budget")),
        "limitations": str(data.get("limitations") or "").strip(),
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
            next_steps.append("Start with mobile-friendly reading, note-taking, and user interviews while arranging library/campus computer access for hands-on steps.")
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


def _score_opportunity(item: dict[str, Any], signals: dict[str, Any]) -> dict[str, Any]:
    interest_tags, goal_tags, required = _as_list(item.get("interestTags")), _as_list(item.get("goalTags")), _as_list(item.get("skills"))
    interests, goals = {_normalise(x) for x in signals["interests"]}, {_normalise(x) for x in signals["goals"]}
    matched_interests = [x for x in interest_tags if _normalise(x) in interests]
    matched_goals = [x for x in goal_tags if _normalise(x) in goals]

    item_text = f"{item.get('title', '')} {item.get('description', '')} {' '.join(interest_tags)}".casefold()
    item_stems = _extract_tokens(item_text, exclude_filler=True)
    context_text = f"{signals['industries']} {signals['activities']}".strip()
    context_stems = _extract_tokens(context_text, exclude_filler=True) if context_text else set()
    context_overlap = sorted(item_stems & context_stems)

    goal_other_stems = _extract_tokens(signals["goal_other"], exclude_filler=True) if signals["goal_other"] else set()
    goal_other_overlap = sorted(item_stems & goal_other_stems)

    skill_entries = signals.get("meaningful_skill_entries") or []
    known = [x for x in required if _skill_matches_experience(x, skill_entries)]
    gaps = [x for x in required if x not in known]

    # 1. Interest alignment (0-35 when provided)
    has_interest_info = bool(interests or context_stems)
    if not has_interest_info:
        interest_score, interest_max, interest_status = 0, 0, "not_provided"
    else:
        interest_max = 35
        interest_target = min(2, len(interest_tags)) if interest_tags else 0
        if interest_target > 0 and len(matched_interests) >= interest_target:
            interest_score = 35
        elif matched_interests:
            interest_score = min(35, len(matched_interests) * 18 + (5 if context_overlap else 0))
        elif context_overlap:
            interest_score = 10
        else:
            interest_score = 0
        interest_status = (
            "strong" if interest_score >= 25
            else "moderate" if interest_score >= 15
            else "weak" if interest_score > 0
            else "not_matched"
        )

    # 2. Goal alignment (0-25 when provided)
    has_goal_info = bool(goals)
    if not has_goal_info:
        goal_score, goal_max, goal_status = 0, 0, "not_provided"
    else:
        goal_max = 25
        goal_target = min(2, len(goal_tags)) if goal_tags else 0
        if goal_target > 0 and len(matched_goals) >= goal_target:
            goal_score = 25
        elif matched_goals:
            goal_score = min(25, len(matched_goals) * 13 + (5 if goal_other_overlap else 0))
        elif goal_other_overlap:
            goal_score = 10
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

    # Profile fit normalization over provided alignment dimensions (requires interests or goals)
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
        earned_alignment = sum(d[1] for d in included)
        effective_denominator = sum(d[2] for d in included)
        score = min(100, round((earned_alignment / effective_denominator) * 100)) if effective_denominator > 0 else 0
        meta_explanation = (
            f"Profile fit ({score}%) is normalized over {effective_denominator} points from provided alignment dimensions "
            f"({', '.join(included_dims)}). Resource compatibility and time feasibility are scored separately."
        )

    strengths = list(matched_interests) + list(matched_goals)
    if known:
        strengths.append(f"Existing skills: {', '.join(known)}")
    if context_overlap:
        strengths.append(f"Connects with your industries/activities ({', '.join(context_overlap[:3])})")
    if goal_other_overlap:
        strengths.append(f"Relates to your stated goal ({', '.join(goal_other_overlap[:3])})")

    next_steps = [f"Investigate the basics of {x}." for x in gaps[:3]]
    for step in resource_steps + time_steps:
        if step not in next_steps:
            next_steps.append(step)
    if not next_steps:
        next_steps = ["Talk to someone working in this area and validate whether the day-to-day work interests you."]

    summary_parts = []
    if matched_interests or matched_goals:
        summary_parts.append("Aligns with your selected interests and goals.")
    elif context_overlap:
        summary_parts.append("Shows partial overlap with the industries or activities you mentioned.")
    elif interests or goals:
        summary_parts.append("Limited direct overlap with the interests and goals you selected.")
    else:
        summary_parts.append("Provide interests or goals to score direction alignment.")

    if resource_dim["status"] == "constrained" and (matched_interests or matched_goals):
        summary_parts.append("Profile alignment is stronger than current device compatibility, so start with low-hardware steps.")
    elif time_dim["status"] == "tight" and (matched_interests or matched_goals):
        summary_parts.append("Profile alignment is solid, though your weekly hours suggest pacing this into small micro-steps.")

    caveats = [
        "This score is a transparent heuristic across provided alignment dimensions — not a validated prediction or live market-demand measure. Execution feasibility (resources and time) is evaluated separately."
    ]
    caveats.extend(resource_notes + time_notes)
    if signals["limitations"]:
        caveats.append("Remember to factor in your personal considerations when choosing your weekly pace.")

    result = dict(item)
    result.update({
        "fitScore": score,
        "matchedInterests": matched_interests,
        "matchedGoals": matched_goals,
        "knownSkills": known,
        "skillGaps": gaps,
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
                "detail": (
                    f"Matched {len(matched_interests)} interest tag(s)" + (f" plus context ({', '.join(context_overlap[:3])})." if context_overlap else ".")
                    if has_interest_info
                    else "Interests and industries were not provided; excluded from profile-fit denominator."
                ),
            },
            "goalAlignment": {
                "score": goal_score,
                "max": goal_max,
                "status": goal_status,
                "includedInProfileFit": "goalAlignment" in included_dims,
                "detail": (
                    f"Matched {len(matched_goals)} goal tag(s)" + (f" plus custom goal ({', '.join(goal_other_overlap[:3])})." if goal_other_overlap else ".")
                    if has_goal_info
                    else "Goals were not provided; excluded from profile-fit denominator."
                ),
            },
            "skillAlignment": {
                "score": skill_score,
                "max": skill_max,
                "status": skill_status,
                "includedInProfileFit": "skillAlignment" in included_dims,
                "detail": f"Matched {len(known)} of {len(required)} listed skill(s)." if skill_entries else "No existing skills provided yet; excluded from profile-fit denominator.",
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
    return result
