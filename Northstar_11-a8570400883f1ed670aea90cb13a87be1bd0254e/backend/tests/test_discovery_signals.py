import unittest

from fastapi.testclient import TestClient

from app.discovery import discover_directions
from app.discovery_signals import extract_inferred_themes
from app.main import app


class DiscoverySignalExtractionAndScoringTests(unittest.TestCase):
    def test_empty_profile_preserves_zero_fit_and_reports_missing_signals(self):
        result = discover_directions({}, max_directions=6)

        self.assertEqual(result["mode"], "transparent-rules")
        for direction in result["directions"]:
            self.assertEqual(direction["fitScore"], 0)
            self.assertEqual(direction["scoringMeta"]["effectiveDenominator"], 0)
            self.assertEqual(direction["scoreBreakdown"]["resourceCompatibility"]["status"], "not_provided")
            self.assertEqual(direction["scoreBreakdown"]["timeFeasibility"]["status"], "not_provided")

        insights = result["profileInsights"]
        self.assertEqual(insights["explicitInterests"], [])
        self.assertEqual(insights["inferredThemes"], [])
        self.assertEqual(insights["extractedThemes"], [])
        self.assertEqual(insights["activeConstraints"], [])
        missing_fields = {item["field"] for item in insights["missingSignals"]}
        self.assertTrue({"interests", "goals", "skills", "weeklyHours", "equipment", "budget"}.issubset(missing_fields))
        self.assertIn("0% profile fit", insights["summaryNote"])

    def test_unrelated_vague_ambiguous_and_negated_prompts_produce_zero_fit_and_no_false_inferences(self):
        adversarial_prompts = [
            "I ate pasta and walked my dog yesterday afternoon.",
            "I am undecided and confused; I just want something fun, creative, flexible, and good that helps people with everyday work.",
            "Maybe something cool in the future where I can learn new things and grow.",
            "I am not interested in coding, finance, or spreadsheets. I hate writing and never want journalism or podcasting.",
            "I don't like artificial intelligence, design, psychology, or startups.",
        ]

        for prompt in adversarial_prompts:
            with self.subTest(prompt=prompt):
                result = discover_directions({"discoveryPrompt": prompt}, max_directions=6)
                insights = result["profileInsights"]
                self.assertEqual(insights["explicitInterests"], [])
                self.assertEqual(insights["inferredThemes"], [])
                self.assertEqual(insights["extractedThemes"], [])
                for direction in result["directions"]:
                    self.assertEqual(direction["fitScore"], 0)
                    self.assertEqual(direction["matchedInterests"], [])

    def test_mixed_positive_and_negated_prompt_infers_only_positive_themes_conservatively(self):
        prompts = [
            "I enjoy biology and drawing, but I'm not interested in coding or finance.",
            "I'm not sure yet, I enjoy biology and drawing without heavy coding or finance.",
        ]
        for prompt in prompts:
            with self.subTest(prompt=prompt):
                themes = extract_inferred_themes(explicit_interests=[], discovery_prompt=prompt)
                theme_names = {entry["theme"] for entry in themes}
                self.assertEqual(theme_names, {"Science", "Design"})

                result = discover_directions({"discoveryPrompt": prompt}, max_directions=6)
                insights = result["profileInsights"]
                self.assertEqual(insights["explicitInterests"], [])
                self.assertEqual({t["theme"] for t in insights["inferredThemes"]}, {"Science", "Design"})
                for entry in insights["inferredThemes"]:
                    self.assertEqual(entry["source"], "inferred_natural_language")
                    self.assertIn("exploratory cue", entry["note"].lower())

                # Inferred themes never pollute explicit matchedInterests and stay conservatively capped
                by_id = {d["id"]: d for d in result["directions"]}
                self.assertIn("science-civic-research", by_id)
                self.assertIn("ux-product-design", by_id)
                for direction_id in ("science-civic-research", "ux-product-design"):
                    item = by_id[direction_id]
                    self.assertEqual(item["matchedInterests"], [])
                    self.assertGreater(item["fitScore"], 0)
                    self.assertLessEqual(item["scoreBreakdown"]["interestAlignment"]["score"], 16)
                    self.assertNotEqual(item["scoreBreakdown"]["interestAlignment"]["status"], "strong")
                    self.assertTrue(
                        any("exploratory hypotheses" in u.lower() for u in item["uncertainties"])
                    )

    def test_explicit_interest_scores_strictly_higher_than_inferred_only_and_is_not_duplicated(self):
        explicit_res = discover_directions({"interests": ["Science"]}, max_directions=12)
        inferred_res = discover_directions(
            {"discoveryPrompt": "I am curious about biology and climate"}, max_directions=12
        )

        explicit_sci = next(d for d in explicit_res["directions"] if d["id"] == "science-civic-research")
        inferred_sci = next(d for d in inferred_res["directions"] if d["id"] == "science-civic-research")

        self.assertGreater(explicit_sci["fitScore"], inferred_sci["fitScore"])
        self.assertEqual(explicit_sci["matchedInterests"], ["Science"])
        self.assertEqual(inferred_sci["matchedInterests"], [])

        # When Science is explicit AND biology is in discoveryPrompt, Science is NOT duplicated in inferredThemes
        combined = discover_directions(
            {"interests": ["Science"], "discoveryPrompt": "I enjoy biology and wireframing"},
            max_directions=6,
        )
        insights = combined["profileInsights"]
        self.assertEqual(insights["explicitInterests"], ["Science"])
        self.assertEqual([t["theme"] for t in insights["inferredThemes"]], ["Design"])
        extracted_sources = {t["theme"]: t["source"] for t in insights["extractedThemes"]}
        self.assertEqual(extracted_sources["Science"], "explicit_interest")
        self.assertEqual(extracted_sources["Design"], "inferred_natural_language")

    def test_broad_explore_possibilities_goal_does_not_inflate_unrelated_directions(self):
        result = discover_directions(
            {
                "interests": ["Finance"],
                "goalTypes": ["Explore possibilities"],
            },
            max_directions=12,
        )
        by_id = {d["id"]: d for d in result["directions"]}
        finance = by_id["data-storytelling-finance"]
        unrelated = by_id["ux-product-design"]

        self.assertGreater(finance["fitScore"], unrelated["fitScore"])
        self.assertLessEqual(unrelated["scoreBreakdown"]["goalAlignment"]["score"], 12)
        self.assertLessEqual(unrelated["fitScore"], 20)

    def test_short_term_long_term_goals_and_limitations_influence_discovery_and_insights(self):
        result = discover_directions(
            {
                "shortTermGoals": "Analyze a public climate dataset for a campus report",
                "longTermGoals": "Work in environmental research",
                "limitations": "Evening study only due to family responsibilities",
                "weeklyHours": 3,
                "equipment": "phone",
                "budget": "tight",
            },
            max_directions=6,
        )

        top_ids = [d["id"] for d in result["directions"][:3]]
        self.assertIn("science-civic-research", top_ids)

        sci = next(d for d in result["directions"] if d["id"] == "science-civic-research")
        self.assertGreater(sci["scoreBreakdown"]["goalAlignment"]["score"], 0)
        self.assertIn("personal considerations", sci["analysis"]["caveat"].lower())

        constraints = result["profileInsights"]["activeConstraints"]
        kinds = {c["kind"] for c in constraints}
        self.assertEqual(kinds, {"weekly_hours", "equipment", "budget", "personal_consideration"})

    def test_constraint_adapted_experiments_are_direction_specific_and_actionable(self):
        phone_result = discover_directions(
            {
                "interests": ["Technology", "Design", "Finance"],
                "weeklyHours": 2,
                "equipment": "phone",
                "budget": "tight",
            },
            max_directions=12,
        )
        by_id = {d["id"]: d for d in phone_result["directions"]}

        web_exp = by_id["indie-web-microtools"]["adaptedExperiment"]
        fin_exp = by_id["data-storytelling-finance"]["adaptedExperiment"]
        ux_exp = by_id["ux-product-design"]["adaptedExperiment"]

        # Concrete, distinct direction-specific steps — not identical generic wording
        self.assertNotEqual(web_exp, fin_exp)
        self.assertNotEqual(fin_exp, ux_exp)
        self.assertIn("paper", web_exp.lower())
        self.assertIn("library", web_exp.lower())
        self.assertIn("expenses", fin_exp.lower())
        self.assertIn("screenshots", ux_exp.lower())
        self.assertIn("25-minute", web_exp.lower())

        # Distinct summaries across different directions (no repetitive boilerplate)
        summaries = {d["analysis"]["summary"] for d in phone_result["directions"][:4]}
        self.assertEqual(len(summaries), 4)

    def test_http_discovery_endpoint_returns_profile_insights_and_preserves_transparent_rules_mode(self):
        client = TestClient(app)
        response = client.post(
            "/api/v1/discovery/directions",
            json={
                "profile": {
                    "discoveryPrompt": "I enjoy biology and wireframing, but I dislike finance.",
                    "weeklyHours": 3,
                    "equipment": "phone",
                },
                "maxDirections": 5,
            },
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["mode"], "transparent-rules")
        self.assertIn("profileInsights", payload)
        self.assertEqual(
            {t["theme"] for t in payload["profileInsights"]["inferredThemes"]},
            {"Science", "Design"},
        )
        self.assertTrue(all(d.get("adaptedExperiment") for d in payload["directions"]))


if __name__ == "__main__":
    unittest.main()
