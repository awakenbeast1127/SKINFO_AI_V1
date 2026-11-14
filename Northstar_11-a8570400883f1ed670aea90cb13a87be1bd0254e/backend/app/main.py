from __future__ import annotations
import json
import os
from typing import Any
import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

load_dotenv()
APP_VERSION = "0.1.0"
LLM_ENABLED = os.getenv("LLM_ENABLED", "false").lower() == "true"
LLM_API_KEY = os.getenv("LLM_API_KEY", "").strip()
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
LLM_MODEL = os.getenv("LLM_MODEL", "").strip()
LLM_TIMEOUT = float(os.getenv("LLM_TIMEOUT_SECONDS", "30"))

app = FastAPI(title="Skinfo AI API", description="Profile-aware opportunity analysis and pathway planning.", version=APP_VERSION)
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"], allow_credentials=True, allow_methods=["GET", "POST"], allow_headers=["*"])

class RecommendationRequest(BaseModel):
    profile: dict[str, Any] = Field(default_factory=dict)
    opportunities: list[dict[str, Any]] = Field(default_factory=list, max_length=30)

def _normalise(value: Any) -> str:
    return str(value or "").strip().casefold()

def _as_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, str) and value.strip():
        return [part.strip() for part in value.split(",") if part.strip()]
    return []

def _profile_signals(profile: dict[str, Any]) -> dict[str, Any]:
    return {
        "interests": _as_list(profile.get("interests")) + _as_list(profile.get("customInterests")),
        "goals": _as_list(profile.get("goalTypes")),
        "technical_skills": _as_list(profile.get("technicalSkills")),
        "soft_skills": _as_list(profile.get("softSkills")),
        "experience": _as_list(profile.get("projects")) + _as_list(profile.get("achievements")),
        "short_term_goals": str(profile.get("shortTermGoals") or ""),
        "long_term_goals": str(profile.get("longTermGoals") or ""),
        "weekly_hours": str(profile.get("weeklyHours") or ""),
        "equipment": str(profile.get("equipment") or ""),
        "budget": str(profile.get("budget") or ""),
        "limitations": str(profile.get("limitations") or ""),
    }

def _score_opportunity(item: dict[str, Any], signals: dict[str, Any]) -> dict[str, Any]:
    interest_tags = _as_list(item.get("interestTags"))
    goal_tags = _as_list(item.get("goalTags"))
    required_skills = _as_list(item.get("skills"))
    interests = {_normalise(x) for x in signals["interests"]}
    goals = {_normalise(x) for x in signals["goals"]}
    existing_skills = {_normalise(x) for x in signals["technical_skills"] + signals["soft_skills"] + signals["experience"]}
    matched_interests = [tag for tag in interest_tags if _normalise(tag) in interests]
    matched_goals = [tag for tag in goal_tags if _normalise(tag) in goals]
    known_skills = [skill for skill in required_skills if _normalise(skill) in existing_skills]
    skill_gaps = [skill for skill in required_skills if _normalise(skill) not in existing_skills]
    interest_score = min(40, len(matched_interests) * 20)
    goal_score = min(30, len(matched_goals) * 15)
    skill_score = 15 if known_skills else (8 if not existing_skills else 0)
    time_score = 10 if signals["weekly_hours"] else 0
    fit_score = min(100, interest_score + goal_score + skill_score + time_score)
    result = dict(item)
    result.update({
        "fitScore": fit_score, "matchedInterests": matched_interests, "matchedGoals": matched_goals,
        "knownSkills": known_skills, "skillGaps": skill_gaps,
        "analysis": {
            "summary": "This is an initial profile match based on the information provided.",
            "strengths": matched_interests + matched_goals,
            "nextSteps": [f"Investigate the basics of {skill}." for skill in skill_gaps[:3]] or ["Talk to someone working in this area and validate whether the day-to-day work interests you."],
            "caveat": "This score is a transparent heuristic, not a validated prediction or live market-demand measure.",
        },
    })
    return result

async def _llm_enrich(profile: dict[str, Any], ranked: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not (LLM_ENABLED and LLM_API_KEY and LLM_MODEL):
        return ranked
    compact_items = [{"id": x.get("id"), "title": x.get("title"), "description": x.get("description"), "skills": x.get("skills", []), "matchedInterests": x.get("matchedInterests", []), "matchedGoals": x.get("matchedGoals", []), "skillGaps": x.get("skillGaps", []), "fitScore": x.get("fitScore")} for x in ranked]
    prompt = {
        "profile": _profile_signals(profile), "opportunities": compact_items,
        "task": "For each opportunity, write concise personalised analysis grounded only in supplied data. Do not invent market facts, salary, demand, competitors, or credentials. Return JSON only: {\"analyses\":[{\"id\":\"...\",\"summary\":\"...\",\"strengths\":[\"...\"],\"nextSteps\":[\"...\"],\"caveat\":\"...\"}]}. Keep nextSteps practical for a student and account for time, equipment and budget."
    }
    body = {"model": LLM_MODEL, "temperature": 0.2, "response_format": {"type": "json_object"}, "messages": [
        {"role": "system", "content": "You are a careful student career exploration assistant. Distinguish evidence from inference."},
        {"role": "user", "content": json.dumps(prompt, ensure_ascii=False)},
    ]}
    try:
        async with httpx.AsyncClient(timeout=LLM_TIMEOUT) as client:
            response = await client.post(f"{LLM_BASE_URL}/chat/completions", headers={"Authorization": f"Bearer {LLM_API_KEY}", "Content-Type": "application/json"}, json=body)
            response.raise_for_status()
            parsed = json.loads(response.json()["choices"][0]["message"]["content"])
            by_id = {entry.get("id"): entry for entry in parsed.get("analyses", []) if isinstance(entry, dict)}
            enriched = []
            for item in ranked:
                analysis = by_id.get(item.get("id"))
                if analysis:
                    item = dict(item)
                    item["analysis"] = {
                        "summary": str(analysis.get("summary") or item["analysis"]["summary"]),
                        "strengths": _as_list(analysis.get("strengths")),
                        "nextSteps": _as_list(analysis.get("nextSteps")),
                        "caveat": str(analysis.get("caveat") or item["analysis"]["caveat"]),
                    }
                enriched.append(item)
            return enriched
    except (httpx.HTTPError, KeyError, IndexError, ValueError, TypeError):
        return ranked

@app.get("/api/v1/health")
async def health() -> dict[str, Any]:
    configured = bool(LLM_ENABLED and LLM_API_KEY and LLM_MODEL)
    return {"status": "ok", "version": APP_VERSION, "llmConfigured": configured, "mode": "llm-assisted" if configured else "transparent-rules"}

@app.post("/api/v1/recommendations")
async def recommendations(request: RecommendationRequest) -> dict[str, Any]:
    if not request.opportunities:
        raise HTTPException(status_code=422, detail="At least one opportunity is required.")
    signals = _profile_signals(request.profile)
    ranked = [_score_opportunity(item, signals) for item in request.opportunities]
    ranked.sort(key=lambda item: item["fitScore"], reverse=True)
    ranked = await _llm_enrich(request.profile, ranked)
    return {
        "mode": "llm-assisted" if LLM_ENABLED and LLM_API_KEY and LLM_MODEL else "transparent-rules",
        "disclaimer": "Recommendations are exploratory suggestions, not guarantees. Market research and source verification are not included in this milestone.",
        "recommendations": ranked,
    }
