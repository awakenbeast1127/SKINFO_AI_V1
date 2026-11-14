import unittest

from app.main import _profile_signals, _score_opportunity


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
        self.assertEqual(result["fitScore"], 8)
        self.assertIn("not a validated prediction", result["analysis"]["caveat"])


if __name__ == "__main__":
    unittest.main()
