import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app.main import app, _profile_signals, _score_opportunity


class RecommendationScoringTests(unittest.TestCase):
    def setUp(self):
        self.opportunity = {
            "id": "ai-tools",
            "title": "AI productivity tools",
            "description": "Build useful tools with AI.",
            "interestTags": ["Artificial Intelligence", "Entrepreneurship"],
            "goalTags": ["Build something of my own"],
            "skills": ["Python", "Prompt design"],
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
        self.assertEqual(result["skillGaps"], ["Prompt design"])
        self.assertGreater(result["fitScore"], 0)

    def test_empty_profile_does_not_claim_matches(self):
        result = _score_opportunity(self.opportunity, _profile_signals({}))

        self.assertEqual(result["matchedInterests"], [])
        self.assertEqual(result["matchedGoals"], [])
        self.assertEqual(result["fitScore"], 0)
        self.assertIn("not a validated prediction", result["analysis"]["caveat"])


class RecommendationModeTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.payload = {
            "profile": {"interests": ["Artificial Intelligence"]},
            "opportunities": [{
                "id": "ai-tools",
                "title": "AI productivity tools",
                "description": "Build useful tools with AI.",
                "interestTags": ["Artificial Intelligence"],
                "goalTags": [],
                "skills": ["Python"],
            }],
        }

    @patch("app.main.LLM_MODEL", "test-model")
    @patch("app.main.LLM_API_KEY", "test-key")
    @patch("app.main.LLM_ENABLED", True)
    @patch("app.main._llm_enrich", new_callable=AsyncMock)
    def test_successful_llm_enrichment_reports_llm_mode(self, mock_enrich):
        ranked = [{
            "id": "ai-tools",
            "fitScore": 20,
            "analysis": {"summary": "Test"},
        }]
        mock_enrich.return_value = (ranked, True)

        response = self.client.post(
            "/api/v1/recommendations",
            json=self.payload,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["mode"], "llm-assisted")

    @patch("app.main.LLM_MODEL", "test-model")
    @patch("app.main.LLM_API_KEY", "test-key")
    @patch("app.main.LLM_ENABLED", True)
    @patch("app.main._llm_enrich", new_callable=AsyncMock)
    def test_failed_llm_enrichment_reports_rules_mode(self, mock_enrich):
        ranked = [{
            "id": "ai-tools",
            "fitScore": 20,
            "analysis": {"summary": "Test"},
        }]
        mock_enrich.return_value = (ranked, False)

        response = self.client.post(
            "/api/v1/recommendations",
            json=self.payload,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["mode"], "transparent-rules")

    @patch("app.main.LLM_MODEL", "")
    @patch("app.main.LLM_API_KEY", "")
    @patch("app.main.LLM_ENABLED", False)
    def test_disabled_llm_reports_rules_mode(self):
        response = self.client.post(
            "/api/v1/recommendations",
            json=self.payload,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["mode"], "transparent-rules")

if __name__ == "__main__":
    unittest.main()
