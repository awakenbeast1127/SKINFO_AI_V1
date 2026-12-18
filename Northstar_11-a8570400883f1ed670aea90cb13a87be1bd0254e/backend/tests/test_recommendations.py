import os
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
from fastapi.testclient import TestClient

from app.main import _profile_signals, _score_opportunity, app


class RecommendationScoringTests(unittest.TestCase):
    def setUp(self):
        self.opportunity = {
            "id": "ai-tools",
            "title": "AI productivity tools",
            "description": "Build useful tools with AI for healthcare and student teams.",
            "interestTags": ["Artificial Intelligence", "Entrepreneurship"],
            "goalTags": ["Build something of my own"],
            "skills": ["Python", "Spreadsheet logic", "Prompt design"],
        }

    def test_matches_interests_goals_and_reports_skill_gaps(self):
        signals = _profile_signals({
            "interests": ["Artificial Intelligence"],
            "goalTypes": ["Build something of my own"],
            "technicalSkills": ["Python"],
            "weeklyHours": 6,
        })
        result = _score_opportunity(self.opportunity, signals)

        self.assertEqual(result["matchedInterests"], ["Artificial Intelligence"])
        self.assertEqual(result["matchedGoals"], ["Build something of my own"])
        self.assertEqual(result["knownSkills"], ["Python"])
        self.assertEqual(result["skillGaps"], ["Spreadsheet logic", "Prompt design"])
        self.assertGreater(result["fitScore"], 0)
        self.assertEqual(result["scoreBreakdown"]["resourceCompatibility"]["status"], "not_provided")
        self.assertEqual(result["scoreBreakdown"]["resourceCompatibility"]["score"], 0)
        self.assertEqual(result["scoreBreakdown"]["timeFeasibility"]["status"], "moderate")

    def test_empty_profile_does_not_claim_matches_or_penalize_missing_fields(self):
        result = _score_opportunity(self.opportunity, _profile_signals({}))

        self.assertEqual(result["matchedInterests"], [])
        self.assertEqual(result["matchedGoals"], [])
        self.assertEqual(result["knownSkills"], [])
        self.assertEqual(result["fitScore"], 0)
        self.assertEqual(result["scoreBreakdown"]["resourceCompatibility"]["status"], "not_provided")
        self.assertEqual(result["scoreBreakdown"]["timeFeasibility"]["status"], "not_provided")
        self.assertIn("not a validated prediction", result["analysis"]["caveat"])

    def test_prose_skill_matching_and_none_yet_handling(self):
        signals = _profile_signals({
            "technicalSkills": "I have used Python scripts and spreadsheets in class",
            "softSkills": "none yet",
        })
        result = _score_opportunity(self.opportunity, signals)

        self.assertEqual(result["knownSkills"], ["Python", "Spreadsheet logic"])
        self.assertEqual(result["skillGaps"], ["Prompt design"])

    def test_distinguishes_strong_interest_fit_from_constrained_resources_and_time(self):
        signals = _profile_signals({
            "interests": ["Artificial Intelligence", "Entrepreneurship"],
            "goalTypes": ["Build something of my own"],
            "industries": "healthcare",
            "weeklyHours": 2,
            "equipment": "phone",
            "budget": "tight",
        })
        result = _score_opportunity(self.opportunity, signals)
        breakdown = result["scoreBreakdown"]

        self.assertEqual(breakdown["interestAlignment"]["status"], "strong")
        self.assertEqual(breakdown["resourceCompatibility"]["status"], "constrained")
        self.assertEqual(breakdown["timeFeasibility"]["status"], "tight")
        self.assertEqual(result["fitScore"], 100)
        self.assertIn("Profile alignment is stronger than current device compatibility", result["analysis"]["summary"])
        self.assertIn("Tight budget", result["analysis"]["caveat"])
        self.assertTrue(any("healthcare" in s.lower() for s in result["analysis"]["strengths"]))

    def test_profile_fit_normalizes_over_provided_dimensions_without_missing_penalty(self):
        signals = _profile_signals({
            "interests": ["Artificial Intelligence", "Entrepreneurship"],
            "goalTypes": ["Build something of my own"],
            "industries": "healthcare",
        })
        result = _score_opportunity(self.opportunity, signals)

        self.assertEqual(result["fitScore"], 100)
        self.assertEqual(result["scoringMeta"]["effectiveDenominator"], 60)
        self.assertEqual(result["scoringMeta"]["includedDimensions"], ["interestAlignment", "goalAlignment"])
        self.assertEqual(result["scoringMeta"]["excludedDimensions"], ["skillAlignment"])
        self.assertEqual(result["scoreBreakdown"]["resourceCompatibility"]["max"], 0)
        self.assertEqual(result["scoreBreakdown"]["timeFeasibility"]["max"], 0)

    def test_resource_and_time_without_interests_or_goals_returns_zero_fit_score(self):
        signals = _profile_signals({
            "weeklyHours": 10,
            "equipment": "full",
            "budget": "none",
            "technicalSkills": "Python",
        })
        result = _score_opportunity(self.opportunity, signals)

        self.assertEqual(result["fitScore"], 0)
        self.assertEqual(result["scoringMeta"]["effectiveDenominator"], 0)
        self.assertEqual(result["scoreBreakdown"]["resourceCompatibility"]["score"], 10)
        self.assertEqual(result["scoreBreakdown"]["resourceCompatibility"]["max"], 10)
        self.assertEqual(result["scoreBreakdown"]["timeFeasibility"]["score"], 10)

    def test_resource_compatibility_adjusts_max_for_optional_fields(self):
        only_eq = _score_opportunity(self.opportunity, _profile_signals({"equipment": "full"}))
        self.assertEqual(only_eq["scoreBreakdown"]["resourceCompatibility"]["score"], 6)
        self.assertEqual(only_eq["scoreBreakdown"]["resourceCompatibility"]["max"], 6)

        only_budget = _score_opportunity(self.opportunity, _profile_signals({"budget": "none"}))
        self.assertEqual(only_budget["scoreBreakdown"]["resourceCompatibility"]["score"], 4)
        self.assertEqual(only_budget["scoreBreakdown"]["resourceCompatibility"]["max"], 4)

    def test_skill_matching_rejects_negations_cross_entry_and_generic_stems(self):
        opp = {
            "id": "combo",
            "title": "Product Builder",
            "description": "Build student products.",
            "interestTags": ["Entrepreneurship"],
            "goalTags": ["Create projects"],
            "skills": ["Python", "User research", "Pricing basics", "Video editing basics"],
        }
        negated = _profile_signals({
            "technicalSkills": "No Python experience. Never used Python",
            "softSkills": "power user, I struggle with pricing",
            "achievements": "biology research",
        })
        neg_res = _score_opportunity(opp, negated)
        self.assertEqual(neg_res["knownSkills"], [])

        legitimate = _profile_signals({
            "projects": "Built a Python study tracker",
            "achievements": "Led video editing for student club",
        })
        leg_res = _score_opportunity(opp, legitimate)
        self.assertEqual(leg_res["knownSkills"], ["Python", "Video editing basics"])


class RecommendationEndpointHttpTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.sample_opps = [
            {
                "id": "ai-tools",
                "title": "AI productivity tools",
                "description": "Build AI tools.",
                "interestTags": ["Artificial Intelligence"],
                "goalTags": ["Create projects"],
                "skills": ["Python"],
            }
        ]

    def test_health_endpoint_reports_configuration_independently(self):
        with patch.dict(os.environ, {"LLM_ENABLED": "false", "RESEARCH_ENABLED": "false"}, clear=False):
            response = self.client.get("/api/v1/health")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["status"], "ok")
        self.assertFalse(data["llmConfigured"])
        self.assertFalse(data["researchConfigured"])
        self.assertEqual(data["mode"], "transparent-rules")

    def test_recommendations_http_returns_transparent_rules_and_breakdown(self):
        with patch.dict(os.environ, {"LLM_ENABLED": "false"}, clear=False):
            response = self.client.post(
                "/api/v1/recommendations",
                json={
                    "profile": {"interests": ["Artificial Intelligence"], "goalTypes": ["Create projects"], "technicalSkills": "Python"},
                    "opportunities": self.sample_opps,
                },
            )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["mode"], "transparent-rules")
        self.assertIn("disclaimer", data)
        rec = data["recommendations"][0]
        self.assertIn("scoreBreakdown", rec)
        self.assertEqual(rec["knownSkills"], ["Python"])

    def test_recommendations_llm_enrichment_and_fallback_on_error(self):
        mock_resp = MagicMock()
        mock_resp.raise_for_status.return_value = None
        mock_resp.json.return_value = {
            "choices": [{"message": {"content": '{"analyses":[{"id":"ai-tools","summary":"Custom LLM summary.","strengths":["AI interest"],"nextSteps":["Build a tiny prototype."],"caveat":"Exploratory only."}]}'}}]
        }
        client = MagicMock()
        client.post = AsyncMock(return_value=mock_resp)

        env = {"LLM_ENABLED": "true", "LLM_API_KEY": "test-key", "LLM_MODEL": "gpt-test"}
        with patch.dict(os.environ, env, clear=False), patch("app.main.httpx.AsyncClient") as factory:
            factory.return_value.__aenter__ = AsyncMock(return_value=client)
            factory.return_value.__aexit__ = AsyncMock(return_value=False)
            ok_resp = self.client.post("/api/v1/recommendations", json={"profile": {"interests": ["Artificial Intelligence"]}, "opportunities": self.sample_opps})

        self.assertEqual(ok_resp.status_code, 200)
        self.assertEqual(ok_resp.json()["mode"], "llm-assisted")
        self.assertEqual(ok_resp.json()["recommendations"][0]["analysis"]["summary"], "Custom LLM summary.")

        failing_client = MagicMock()
        failing_client.post = AsyncMock(side_effect=httpx.ConnectError("offline"))
        with patch.dict(os.environ, env, clear=False), patch("app.main.httpx.AsyncClient") as factory:
            factory.return_value.__aenter__ = AsyncMock(return_value=failing_client)
            factory.return_value.__aexit__ = AsyncMock(return_value=False)
            fb_resp = self.client.post("/api/v1/recommendations", json={"profile": {"interests": ["Artificial Intelligence"]}, "opportunities": self.sample_opps})

        self.assertEqual(fb_resp.status_code, 200)
        self.assertEqual(fb_resp.json()["mode"], "transparent-rules")
        self.assertGreater(fb_resp.json()["recommendations"][0]["fitScore"], 0)



if __name__ == "__main__":
    unittest.main()
