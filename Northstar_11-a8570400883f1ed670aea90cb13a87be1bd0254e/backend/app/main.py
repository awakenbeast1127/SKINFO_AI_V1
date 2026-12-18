from __future__ import annotations

import json
import os
import re
from typing import Any, Literal

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from app.catalog import CatalogLoadError
from app.discovery import DiscoveryRequest, DiscoveryResponse, discover_directions
from app.evidence import EvidenceAssessmentReport, evaluate_evidence
from app.research import ResearchProviderError, TavilyResearchProvider

load_dotenv()
APP_VERSION = "0.2.0"


def _get_settings() -> dict[str, Any]:
    return {
        "llm_enabled": os.getenv("LLM_ENABLED", "false").lower() == "true",
        "llm_api_key": os.getenv("LLM_API_KEY", "").strip(),
        "llm_base_url": os.getenv("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/"),
        "llm_model": os.getenv("LLM_MODEL", "").strip(),
        "llm_timeout": float(os.getenv("LLM_TIMEOUT_SECONDS", "30")),
        "research_enabled": os.getenv("RESEARCH_ENABLED", "false").lower() == "true",
        "research_provider": os.getenv("RESEARCH_PROVIDER", "tavily").strip().lower(),
        "research_api_key": os.getenv("RESEARCH_API_KEY", "").strip(),
        "research_base_url": os.getenv("RESEARCH_BASE_URL", "https://api.tavily.com").rstrip("/"),
        "research_timeout": float(os.getenv("RESEARCH_TIMEOUT_SECONDS", "25")),
    }

app = FastAPI(title="Skinfo AI API", description="Profile-aware opportunity analysis and evidence-backed research.", version=APP_VERSION)
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:5174", "http://127.0.0.1:5174"], allow_credentials=True, allow_methods=["GET", "POST"], allow_headers=["*"])


class RecommendationRequest(BaseModel):
    profile: dict[str, Any] = Field(default_factory=dict)
    opportunities: list[dict[str, Any]] = Field(default_factory=list, max_length=30)


class ResearchRequest(BaseModel):
    query: str = Field(min_length=8, max_length=400)
    max_results: int = Field(default=5, ge=1, le=8)
    topic: Literal["general", "news", "finance"] = "general"
    time_range: Literal["day", "week", "month", "year"] | None = None


class EvidenceEvaluationRequest(BaseModel):
    query: str = Field(min_length=3, max_length=400)
    sources: list[dict[str, Any]] = Field(default_factory=list, max_length=50)


_EMPTY_PROFILE_PHRASES = {"none", "none yet", "nothing", "nothing yet", "n/a", "na", "no experience", "not yet"}
_SKILL_FILLER_WORDS = {"basic", "basics", "intro", "introduction", "logic", "tools", "tool", "skills", "skill", "a", "an", "and", "of", "the", "for", "with", "using"}
_AMBIGUOUS_SINGLE_STEMS = {"automation", "content", "data", "design", "editing", "interviewing", "management", "offer", "planning", "pricing", "prototyping", "research", "scheduling", "scripting", "user", "video", "writing"}
_STOPWORDS = {"a", "an", "and", "are", "as", "at", "be", "for", "from", "have", "i", "in", "into", "is", "it", "my", "of", "on", "or", "some", "that", "the", "to", "with"}
_NEGATION_CUE_RE = re.compile(r"(?<![a-z0-9-])(?:no|not|never|without|lack|lacking|zero|don't|dont|haven't|havent|hasn't|hasnt|can't|cant|cannot)(?![a-z0-9-])", re.IGNORECASE)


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


def _profile_signals(profile: dict[str, Any]) -> dict[str, Any]:
    meaningful_entries = (
        _split_experience_clauses(profile.get("technicalSkills"))
        + _split_experience_clauses(profile.get("softSkills"))
        + _split_experience_clauses(profile.get("projects"))
        + _split_experience_clauses(profile.get("achievements"))
    )
    goal_other = str(profile.get("goalOther") or "").strip()
    goals = _dedupe_preserve(_as_list(profile.get("goalTypes")) + ([goal_other] if goal_other else []))
    return {
        "interests": _dedupe_preserve(_as_list(profile.get("interests")) + _as_list(profile.get("customInterests"))),
        "goals": goals,
        "goal_other": goal_other,
        "industries": str(profile.get("industries") or "").strip(),
        "activities": str(profile.get("activities") or "").strip(),
        "technical_skills": _as_list(profile.get("technicalSkills")),
        "soft_skills": _as_list(profile.get("softSkills")),
        "experience": _as_list(profile.get("projects")) + _as_list(profile.get("achievements")),
        "meaningful_skill_entries": meaningful_entries,
        "short_term_goals": str(profile.get("shortTermGoals") or "").strip(),
        "long_term_goals": str(profile.get("longTermGoals") or "").strip(),
        "weekly_hours": _parse_weekly_hours(profile.get("weeklyHours")),
        "equipment": _normalise(profile.get("equipment")),
        "budget": _normalise(profile.get("budget")),
        "limitations": str(profile.get("limitations") or "").strip(),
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

    caveats = ["This score is a transparent heuristic across provided alignment dimensions — not a validated prediction or live market-demand measure. Execution feasibility (resources and time) is evaluated separately."]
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






async def _llm_enrich(
    profile: dict[str, Any],
    ranked: list[dict[str, Any]],
    settings: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], bool]:
    cfg = settings or _get_settings()

    if not (cfg["llm_enabled"] and cfg["llm_api_key"] and cfg["llm_model"]):
        return ranked, False

    compact = [
        {
            key: item.get(key)
            for key in (
                "id",
                "title",
                "description",
                "skills",
                "matchedInterests",
                "matchedGoals",
                "knownSkills",
                "skillGaps",
                "fitScore",
                "scoringMeta",
                "scoreBreakdown",
            )
        }
        for item in ranked
    ]

    prompt = {
        "profile": _profile_signals(profile),
        "opportunities": compact,
        "task": (
            'Return JSON only: {"analyses":[{"id":"...","summary":"...",'
            '"strengths":["..."],"nextSteps":["..."],"caveat":"..."}]}. '
            "Ground all analysis only in supplied data; do not invent market facts."
        ),
    }

    body = {
        "model": cfg["llm_model"],
        "temperature": 0.2,
        "response_format": {"type": "json_object"},
        "messages": [
            {
                "role": "system",
                "content": (
                    "You are a careful student career exploration assistant. "
                    "Distinguish evidence from inference."
                ),
            },
            {
                "role": "user",
                "content": json.dumps(prompt, ensure_ascii=False),
            },
        ],
    }

    try:
        async with httpx.AsyncClient(timeout=cfg["llm_timeout"]) as client:
            response = await client.post(
                f"{cfg['llm_base_url']}/chat/completions",
                headers={
                    "Authorization": f"Bearer {cfg['llm_api_key']}",
                    "Content-Type": "application/json",
                },
                json=body,
            )
            response.raise_for_status()

            parsed = json.loads(
                response.json()["choices"][0]["message"]["content"]
            )

        if not isinstance(parsed, dict):
            return ranked, False

        by_id = {
            entry.get("id"): entry
            for entry in parsed.get("analyses", [])
            if isinstance(entry, dict)
        }

        enriched_any = False

        for item in ranked:
            analysis = by_id.get(item.get("id"))

            if analysis:
                enriched_any = True
                item["analysis"] = {
                    "summary": str(
                        analysis.get("summary")
                        or item["analysis"]["summary"]
                    ),
                    "strengths": (
                        _as_list(analysis.get("strengths"))
                        or item["analysis"]["strengths"]
                    ),
                    "nextSteps": (
                        _as_list(analysis.get("nextSteps"))
                        or item["analysis"]["nextSteps"]
                    ),
                    "caveat": str(
                        analysis.get("caveat")
                        or item["analysis"]["caveat"]
                    ),
                }

        return ranked, enriched_any

    except (
        httpx.HTTPError,
        KeyError,
        IndexError,
        ValueError,
        TypeError,
        AttributeError,
    ):
        return ranked, False


@app.get("/api/v1/health")
async def health() -> dict[str, Any]:
    cfg = _get_settings()
    llm = bool(cfg["llm_enabled"] and cfg["llm_api_key"] and cfg["llm_model"])
    research = bool(cfg["research_enabled"] and cfg["research_provider"] == "tavily" and cfg["research_api_key"])
    return {"status": "ok", "version": APP_VERSION, "llmConfigured": llm, "researchConfigured": research,
            "researchProvider": cfg["research_provider"] if research else None, "mode": "llm-assisted" if llm else "transparent-rules"}


@app.post("/api/v1/recommendations")
async def recommendations(request: RecommendationRequest) -> dict[str, Any]:
    if not request.opportunities:
        raise HTTPException(status_code=422, detail="At least one opportunity is required.")

    cfg = _get_settings()
    signals = _profile_signals(request.profile)

    ranked = [_score_opportunity(x, signals) for x in request.opportunities]
    ranked.sort(key=lambda x: x["fitScore"], reverse=True)

    ranked, used_llm = await _llm_enrich(request.profile, ranked, cfg)

    return {
        "mode": "llm-assisted" if used_llm else "transparent-rules",
        "disclaimer": (
            "Recommendations are exploratory suggestions, not guarantees. "
            "Market research and source verification are not included in this recommendation response."
        ),
        "recommendations": ranked,
    }


@app.post("/api/v1/research/search")
async def research_search(request: ResearchRequest) -> dict[str, Any]:
    cfg = _get_settings()
    if not cfg["research_enabled"] or not cfg["research_api_key"]:
        raise HTTPException(status_code=503, detail="Live research is not configured. Set RESEARCH_ENABLED=true and add a server-side RESEARCH_API_KEY.")
    if cfg["research_provider"] != "tavily":
        raise HTTPException(status_code=503, detail=f"Unsupported research provider: {cfg['research_provider']}")
    provider = TavilyResearchProvider(cfg["research_api_key"], cfg["research_base_url"], cfg["research_timeout"])
    try:
        sources = await provider.search(request.query, request.max_results, request.topic, request.time_range)
    except httpx.TimeoutException:
        raise HTTPException(status_code=504, detail="The research provider timed out. Try again shortly.")
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code in (401, 403):
            detail = "The research provider rejected the API key. Check RESEARCH_API_KEY."
        elif exc.response.status_code == 429:
            detail = "The research provider rate limit or quota was reached. Check your provider usage."
        else:
            detail = f"The research provider returned HTTP {exc.response.status_code}."
        raise HTTPException(status_code=502, detail=detail)
    except (httpx.HTTPError, ResearchProviderError):
        raise HTTPException(status_code=502, detail="The research provider could not complete this search.")
    return {"status": "ok", "provider": cfg["research_provider"], "query": request.query, "sources": sources,
            "evidence_note": "These are retrieved source snippets, not verified conclusions. Claims about demand, competition, revenue or career outcomes require further source review and cross-checking."}


@app.post("/api/v1/research/evaluate", response_model=EvidenceAssessmentReport)
async def research_evaluate(request: EvidenceEvaluationRequest) -> EvidenceAssessmentReport:
    return evaluate_evidence(query=request.query, raw_sources=request.sources)


@app.post("/api/v1/discovery/directions", response_model=DiscoveryResponse)
async def discovery_directions(request: DiscoveryRequest) -> DiscoveryResponse:
    try:
        payload = discover_directions(
            request.profile,
            max_directions=request.maxDirections,
            signals_fn=_profile_signals,
            score_fn=_score_opportunity,
        )
        return DiscoveryResponse.model_validate(payload)
    except CatalogLoadError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    ranked = [_score_opportunity(item, signals) for item in request.opportunities]
    ranked.sort(key=lambda item: item["fitScore"], reverse=True)
    ranked, llm_used = await _llm_enrich(request.profile, ranked)
    return {
        "mode": "llm-assisted" if llm_used else "transparent-rules",
        "disclaimer": "Recommendations are exploratory suggestions, not guarantees. Market research and source verification are not included in this milestone.",
        "recommendations": ranked,
    }

