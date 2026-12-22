import unittest

from fastapi.testclient import TestClient

from app.catalog import load_catalog_dicts
from app.discovery import discover_directions
from app.discovery_signals import (
    _CONCEPT_LEXICON,
    analyze_profile_language,
    build_adapted_experiment,
    extract_inferred_themes,
    extract_positive_text_for_overlap,
)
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
        # Verify no internal provenance keys leak into serialized responses
        for direction in payload["directions"]:
            self.assertFalse(any(key.startswith("_") for key in direction.keys()))
        for entry in payload["profileInsights"]["inferredThemes"]:
            self.assertFalse(any(key.startswith("_") for key in entry.keys()))

    def test_neither_nor_and_post_subject_negations_produce_zero_fit_and_zero_overlap(self):
        rejected_cases = [
            ("I am interested in neither coding nor finance.", ("coding", "finance")),
            ("Neither AI nor design appeals to me.", ("ai", "design")),
            ("I am interested in neither technology nor business.", ("technology", "business")),
            ("I don't want coding, nor do I want finance.", ("coding", "finance")),
            ("Coding and finance do not appeal to me.", ("coding", "finance")),
        ]

        for prompt, forbidden_words in rejected_cases:
            with self.subTest(prompt=prompt):
                self.assertEqual(
                    extract_inferred_themes(explicit_interests=[], discovery_prompt=prompt),
                    [],
                )
                positive_text = extract_positive_text_for_overlap(prompt).lower()
                for word in forbidden_words:
                    self.assertNotIn(word, positive_text.split())

                result = discover_directions({"discoveryPrompt": prompt}, max_directions=12)
                self.assertEqual(result["profileInsights"]["inferredThemes"], [])
                self.assertEqual(result["profileInsights"]["extractedThemes"], [])
                for direction in result["directions"]:
                    self.assertEqual(direction["matchedInterests"], [])
                    self.assertEqual(direction["fitScore"], 0)

    def test_positive_correlative_contrast_double_negative_and_beginner_learning_intent(self):
        # 1. Positive correlative: "not only ... but also ..." retains both
        not_only_prompt = "I am interested not only in coding but also in finance."
        not_only_themes = {
            t["theme"]
            for t in extract_inferred_themes(explicit_interests=[], discovery_prompt=not_only_prompt)
        }
        self.assertEqual(not_only_themes, {"Technology", "Finance"})
        not_only_positive = extract_positive_text_for_overlap(not_only_prompt).lower()
        self.assertIn("coding", not_only_positive)
        self.assertIn("finance", not_only_positive)

        # 2. Contrast with "although": reject Technology, retain Science
        although_prompt = "I dislike coding, although I enjoy biology."
        although_themes = {
            t["theme"]
            for t in extract_inferred_themes(explicit_interests=[], discovery_prompt=although_prompt)
        }
        self.assertEqual(although_themes, {"Science"})
        although_positive = extract_positive_text_for_overlap(although_prompt).lower()
        self.assertNotIn("coding", although_positive)
        self.assertIn("biology", although_positive)

        # 3. Double negative: "I don't dislike design." is NOT treated as a negative interest
        double_neg_prompt = "I don't dislike design."
        double_neg_themes = {
            t["theme"]
            for t in extract_inferred_themes(explicit_interests=[], discovery_prompt=double_neg_prompt)
        }
        self.assertEqual(double_neg_themes, {"Design"})
        self.assertIn("design", extract_positive_text_for_overlap(double_neg_prompt).lower())
        double_neg_res = discover_directions({"discoveryPrompt": double_neg_prompt}, max_directions=12)
        ux = next(d for d in double_neg_res["directions"] if d["id"] == "ux-product-design")
        self.assertGreater(ux["fitScore"], 0)

        # 4. Lack of experience + learning intent: do not confuse beginner status with disinterest
        beginner_prompt = "I have no experience in finance, but I want to learn it."
        beginner_themes = {
            t["theme"]
            for t in extract_inferred_themes(explicit_interests=[], discovery_prompt=beginner_prompt)
        }
        self.assertEqual(beginner_themes, {"Finance"})
        self.assertIn("finance", extract_positive_text_for_overlap(beginner_prompt).lower())
        beginner_res = discover_directions({"discoveryPrompt": beginner_prompt}, max_directions=12)
        fin = next(d for d in beginner_res["directions"] if d["id"] == "data-storytelling-finance")
        self.assertGreater(fin["fitScore"], 0)
        self.assertEqual(fin["knownSkills"], [])

        # Bare lack of experience without learning intent stays conservative (0% fit)
        bare_lack = discover_directions(
            {"discoveryPrompt": "I have no experience in finance."}, max_directions=12
        )
        self.assertEqual(bare_lack["profileInsights"]["inferredThemes"], [])
        self.assertTrue(all(d["fitScore"] == 0 for d in bare_lack["directions"]))

    def test_multi_constraint_experiment_adaptation_covers_all_active_constraints_cleanly(self):
        # 1. Full equipment + tight budget + 2 weekly hours
        full_tight_2h = discover_directions(
            {
                "interests": ["Finance", "Artificial Intelligence"],
                "equipment": "full",
                "budget": "tight",
                "weeklyHours": 2,
            },
            max_directions=12,
        )
        by_id_1 = {d["id"]: d for d in full_tight_2h["directions"]}
        fin_exp = by_id_1["data-storytelling-finance"]["adaptedExperiment"].lower()
        self.assertIn("30 minutes", fin_exp)
        self.assertIn("free", fin_exp)
        # ai-productivity-tools tight_time already names "free AI prompt" -> no duplicate generic free sentence
        ai_exp = by_id_1["ai-productivity-tools"]["adaptedExperiment"].lower()
        self.assertIn("25-minute", ai_exp)
        self.assertEqual(ai_exp.count("free"), 1)

        # 2. Limited internet + 2 weekly hours
        limited_2h = discover_directions(
            {
                "interests": ["Technology"],
                "equipment": "limited",
                "weeklyHours": 2,
            },
            max_directions=12,
        )
        web_limited = next(
            d for d in limited_2h["directions"] if d["id"] == "indie-web-microtools"
        )["adaptedExperiment"].lower()
        self.assertIn("offline", web_limited)
        self.assertIn("2 hr(s)/week", web_limited)

        # 3. Phone + tight budget + 2 weekly hours
        phone_tight_2h = discover_directions(
            {
                "interests": ["Design"],
                "equipment": "phone",
                "budget": "tight",
                "weeklyHours": 2,
            },
            max_directions=12,
        )
        ux_phone = next(
            d for d in phone_tight_2h["directions"] if d["id"] == "ux-product-design"
        )["adaptedExperiment"].lower()
        self.assertIn("phone", ux_phone)
        self.assertIn("2 hr(s)/week", ux_phone)
        self.assertIn("free", ux_phone)

        # 4. No device + personal limitations (never assumes phone ownership across any catalog direction)
        no_device = discover_directions(
            {
                "interests": ["Design", "Finance", "Science"],
                "equipment": "none",
                "limitations": "evening study only due to family care",
            },
            max_directions=12,
        )
        for direction in no_device["directions"]:
            exp = direction["adaptedExperiment"].lower()
            self.assertNotIn("phone", exp, msg=f"no_device experiment assumed phone for {direction['id']}")
            self.assertIn("evening study only due to family care", exp)

    def test_selection_reason_provenance_accurately_reflects_actual_match_source(self):
        # 1. Explicit interest
        explicit_res = discover_directions({"interests": ["Design"]}, max_directions=12)
        ux_explicit = next(d for d in explicit_res["directions"] if d["id"] == "ux-product-design")
        self.assertIn("Design", ux_explicit["selectionReason"])
        self.assertNotIn("inferred theme", ux_explicit["selectionReason"].lower())

        # 2. Inferred theme from discoveryPrompt
        inferred_res = discover_directions(
            {"discoveryPrompt": "I enjoy biology and ecology."}, max_directions=12
        )
        sci_inferred = next(d for d in inferred_res["directions"] if d["id"] == "science-civic-research")
        self.assertIn("inferred theme", sci_inferred["selectionReason"].lower())
        self.assertIn("discovery prompt", sci_inferred["selectionReason"].lower())
        # An unmatched direction in the same response must NOT be labeled as an inferred-theme match
        fin_unmatched = next(d for d in inferred_res["directions"] if d["id"] == "data-storytelling-finance")
        self.assertEqual(fin_unmatched["fitScore"], 0)
        self.assertNotIn("inferred theme", fin_unmatched["selectionReason"].lower())
        self.assertFalse(
            any("exploratory hypotheses" in u.lower() for u in fin_unmatched["uncertainties"])
        )

        # 3. Discovery prompt direct wording overlap with ZERO inferred themes
        prompt_wording_res = discover_directions(
            {"discoveryPrompt": "I want to make a simple campus calculator or checklist."},
            max_directions=12,
        )
        self.assertEqual(prompt_wording_res["profileInsights"]["inferredThemes"], [])
        web_prompt = next(
            d for d in prompt_wording_res["directions"] if d["id"] == "indie-web-microtools"
        )
        self.assertGreater(web_prompt["fitScore"], 0)
        self.assertIn("discovery prompt", web_prompt["selectionReason"].lower())
        self.assertNotIn("inferred theme", web_prompt["selectionReason"].lower())

        # 4. Written goals direct wording overlap with ZERO inferred themes
        goals_only_res = discover_directions(
            {"shortTermGoals": "Fix messy forms and manual follow-ups for local clubs."},
            max_directions=12,
        )
        self.assertEqual(goals_only_res["profileInsights"]["inferredThemes"], [])
        nocode_goal = next(
            d for d in goals_only_res["directions"] if d["id"] == "no-code-service-studio"
        )
        self.assertGreater(nocode_goal["fitScore"], 0)
        self.assertIn("written goals", nocode_goal["selectionReason"].lower())
        self.assertNotIn("inferred theme", nocode_goal["selectionReason"].lower())

        # 5. Industries/activities pure wording overlap without inferred themes
        ind_only_res = discover_directions(
            {"industries": "educational media", "activities": "curating hobby interviews"},
            max_directions=12,
        )
        self.assertEqual(ind_only_res["profileInsights"]["inferredThemes"], [])
        comm_ind = next(
            d for d in ind_only_res["directions"] if d["id"] == "community-creator-media"
        )
        self.assertGreater(comm_ind["fitScore"], 0)
        self.assertIn("industries or activities", comm_ind["selectionReason"].lower())
        self.assertNotIn("inferred theme", comm_ind["selectionReason"].lower())

    def test_mandatory_and_extended_natural_language_behavioral_matrix(self):
        cases = [
            # (prompt, expected_themes, forbidden_themes, expect_all_zero_fit)
            ("I have no experience in finance, but I want to learn it.", {"Finance"}, {"Technology"}, False),
            ("I have no experience in finance, but I don't want to learn it.", set(), {"Finance"}, True),
            ("I don't like coding and enjoy biology.", {"Science"}, {"Technology"}, False),
            ("I don't like coding and finance.", set(), {"Technology", "Finance"}, True),
            ("I dislike coding, although I enjoy biology.", {"Science"}, {"Technology"}, False),
            ("I don't dislike design.", {"Design"}, set(), False),
            ("I don't like design.", set(), {"Design"}, True),
            ("I am interested in neither coding nor finance.", set(), {"Technology", "Finance"}, True),
            ("Not only coding but also finance interests me.", {"Technology", "Finance"}, set(), False),
            ("I have no experience in finance.", set(), {"Finance"}, True),
            # Extended mixed, multi-interest, contradictory, and ambiguous cases
            ("I enjoy biology and hate coding.", {"Science"}, {"Technology"}, False),
            ("I enjoy biology, wireframing, and storytelling.", {"Science", "Design", "Writing"}, set(), False),
            ("I like coding, but I hate coding.", set(), {"Technology"}, True),
            ("I'm not sure whether coding or finance is for me.", set(), {"Technology", "Finance"}, True),
        ]

        for prompt, expected_themes, forbidden_themes, expect_all_zero_fit in cases:
            with self.subTest(prompt=prompt):
                result = discover_directions({"discoveryPrompt": prompt}, max_directions=12)
                inferred = {t["theme"] for t in result["profileInsights"]["inferredThemes"]}
                self.assertEqual(inferred, expected_themes)
                self.assertTrue(inferred.isdisjoint(forbidden_themes))

                for direction in result["directions"]:
                    self.assertEqual(direction["matchedInterests"], [])
                    if expect_all_zero_fit:
                        self.assertEqual(direction["fitScore"], 0)

                if not expect_all_zero_fit:
                    self.assertTrue(any(d["fitScore"] > 0 for d in result["directions"]))

    def test_scoring_invariants_unrelated_prose_with_skills_broad_goals_and_determinism(self):
        # Unrelated prose + technicalSkills must NOT unlock artificial skill-only fit scores
        unrelated_with_skills = discover_directions(
            {
                "discoveryPrompt": "I ate pasta and walked my dog yesterday.",
                "technicalSkills": "Wireframing, Python, Spreadsheet logic",
            },
            max_directions=12,
        )
        denoms = {
            direction["scoringMeta"]["effectiveDenominator"]
            for direction in unrelated_with_skills["directions"]
        }
        self.assertEqual(len(denoms), 1)
        for direction in unrelated_with_skills["directions"]:
            self.assertEqual(direction["fitScore"], 0)
            self.assertEqual(direction["scoringMeta"]["earnedAlignmentPoints"], 0)
            self.assertFalse(direction["scoreBreakdown"]["skillAlignment"]["includedInProfileFit"])

        # Vague exploratory goal alone must stay modest (never appear highly suitable)
        broad_only = discover_directions(
            {"goalTypes": ["Explore possibilities"]},
            max_directions=12,
        )
        for direction in broad_only["directions"]:
            self.assertLessEqual(direction["fitScore"], 25)
            self.assertNotIn("Strong profile alignment", direction["selectionReason"])

        # Deterministic ranking stability & strict score bounds across repeated calls
        profile = {
            "interests": ["Design"],
            "discoveryPrompt": "I enjoy biology and storytelling, not coding.",
            "goalTypes": ["Create projects"],
            "technicalSkills": "Wireframing",
            "weeklyHours": 4,
            "equipment": "limited",
            "budget": "tight",
        }
        run_a = discover_directions(profile, max_directions=12)
        run_b = discover_directions(profile, max_directions=12)
        self.assertEqual(
            [(d["id"], d["fitScore"]) for d in run_a["directions"]],
            [(d["id"], d["fitScore"]) for d in run_b["directions"]],
        )
        for direction in run_a["directions"]:
            self.assertGreaterEqual(direction["fitScore"], 0)
            self.assertLessEqual(direction["fitScore"], 100)
            for dim in direction["scoreBreakdown"].values():
                self.assertGreaterEqual(dim["score"], 0)
                self.assertLessEqual(dim["score"], dim["max"])

    def test_all_12_baseline_directions_produce_feasible_non_contradictory_adapted_experiments(self):
        constraint_profiles = [
            (
                "no_device_tight_all",
                {
                    "equipment": "none",
                    "budget": "tight",
                    "weeklyHours": 2,
                    "limitations": "evening study only",
                },
                ("phone", "smartphone", "screenshot", "voice note", "figma", "libreoffice"),
            ),
            (
                "phone_tight_all",
                {
                    "equipment": "phone",
                    "budget": "tight",
                    "weeklyHours": 2,
                    "limitations": "commute reading",
                },
                ("figma", "libreoffice"),
            ),
            (
                "limited_internet_tight_all",
                {
                    "equipment": "limited",
                    "budget": "tight",
                    "weeklyHours": 2,
                },
                (),
            ),
            (
                "full_tight_budget_and_time",
                {
                    "equipment": "full",
                    "budget": "tight",
                    "weeklyHours": 2,
                },
                (),
            ),
        ]

        for label, profile, forbidden_substrings in constraint_profiles:
            with self.subTest(profile=label):
                result = discover_directions(profile, max_directions=12)
                self.assertEqual(len(result["directions"]), 12)
                for direction in result["directions"]:
                    exp = direction["adaptedExperiment"]
                    exp_lower = exp.lower()
                    self.assertTrue(exp)
                    self.assertLessEqual(len(exp), 1000)
                    for bad in forbidden_substrings:
                        self.assertNotIn(
                            bad,
                            exp_lower,
                            msg=f"{label} produced contradictory '{bad}' in {direction['id']}: {exp}",
                        )
                    # Budget constraint respected across every direction
                    self.assertTrue(
                        any(term in exp_lower for term in ("free", "zero-cost", "zero cost", "zero upfront", "zero software", "zero paid", "no paid")),
                        msg=f"{label} missing zero-cost/free guidance in {direction['id']}: {exp}",
                    )
                    # Weekly time constraint respected across every direction
                    self.assertTrue(
                        any(term in exp_lower for term in ("minute", "hr(s)/week")),
                        msg=f"{label} missing time-scoped guidance in {direction['id']}: {exp}",
                    )

    def test_public_api_responses_never_leak_private_underscore_metadata(self):
        def assert_no_private_keys(obj, path="root"):
            if isinstance(obj, dict):
                for key, value in obj.items():
                    self.assertFalse(
                        str(key).startswith("_"),
                        msg=f"Private metadata key leaked at {path}.{key}",
                    )
                    assert_no_private_keys(value, f"{path}.{key}")
            elif isinstance(obj, list):
                for idx, item in enumerate(obj):
                    assert_no_private_keys(item, f"{path}[{idx}]")

        client = TestClient(app)
        disc_resp = client.post(
            "/api/v1/discovery/directions",
            json={
                "profile": {
                    "interests": ["Design"],
                    "discoveryPrompt": "I have no experience in finance, but I want to learn it.",
                    "shortTermGoals": "Build a clean portfolio",
                    "weeklyHours": 2,
                    "equipment": "phone",
                    "budget": "tight",
                },
                "maxDirections": 12,
            },
        )
        self.assertEqual(disc_resp.status_code, 200)
        disc_payload = disc_resp.json()
        assert_no_private_keys(disc_payload)
        self.assertEqual(disc_payload["mode"], "transparent-rules")
        self.assertEqual(len(disc_payload["directions"]), 12)

        rec_resp = client.post(
            "/api/v1/recommendations",
            json={
                "profile": {
                    "discoveryPrompt": "Not only coding but also finance interests me.",
                    "weeklyHours": 3,
                    "equipment": "limited",
                },
                "opportunities": [
                    {
                        "id": "custom-1",
                        "title": "Financial scripting",
                        "description": "Build small Python scripts for budgets.",
                        "interestTags": ["Technology", "Finance"],
                        "goalTags": ["Create projects"],
                        "skills": ["Python"],
                    }
                ],
            },
        )
        self.assertEqual(rec_resp.status_code, 200)
        assert_no_private_keys(rec_resp.json())

    def test_coordinated_clause_polarity_matrix_preserves_positive_interests(self):
        cases = [
            # (label, prompt, expected_inferred, expected_rejected, expected_positive_word, forbidden_positive_word)
            (
                "case_a_enjoy_and_no_interest",
                "I enjoy biology and have no interest in coding.",
                {"Science"},
                {"Technology"},
                "biology",
                "coding",
            ),
            (
                "case_b_interested_and_never_studied",
                "I am interested in biology and have never studied coding.",
                {"Science"},
                set(),
                "biology",
                "coding",
            ),
            (
                "case_c_love_and_no_experience",
                "I love finance and have no experience in coding.",
                {"Finance"},
                set(),
                "finance",
                "coding",
            ),
            (
                "case_d_enjoy_and_i_am_not_interested",
                "I enjoy biology and I am not interested in coding.",
                {"Science"},
                {"Technology"},
                "biology",
                "coding",
            ),
            (
                "case_e_enjoy_and_do_not_want_to_learn",
                "I enjoy biology and do not want to learn coding.",
                {"Science"},
                {"Technology"},
                "biology",
                "coding",
            ),
            (
                "coordinated_beginner_with_positive_learning_continuation",
                "I enjoy biology and I've never tried coding, but I'd like to learn it.",
                {"Science", "Technology"},
                set(),
                "biology",
                "",
            ),
            (
                "coordinated_beginner_with_rejected_learning_continuation",
                "I enjoy biology and I've never tried coding, and I don't want to learn it.",
                {"Science"},
                {"Technology"},
                "biology",
                "coding",
            ),
        ]

        for label, prompt, expected_inferred, expected_rejected, pos_word, forbidden_word in cases:
            with self.subTest(case=label):
                analysis = analyze_profile_language(
                    explicit_interests=[], discovery_prompt=prompt
                )
                inferred = {t["theme"] for t in analysis.inferred_themes}
                self.assertEqual(inferred, expected_inferred)
                self.assertEqual(set(analysis.rejected_themes), expected_rejected)

                pos_text = analysis.positive_text_by_field["discoveryPrompt"].lower()
                self.assertIn(pos_word, pos_text)
                if forbidden_word:
                    self.assertNotIn(forbidden_word, pos_text)

                result = discover_directions({"discoveryPrompt": prompt}, max_directions=12)
                self.assertEqual(
                    {t["theme"] for t in result["profileInsights"]["inferredThemes"]},
                    expected_inferred,
                )
                self.assertTrue(any(d["fitScore"] > 0 for d in result["directions"]))
                if "Technology" in expected_rejected:
                    web = next(d for d in result["directions"] if d["id"] == "indie-web-microtools")
                    self.assertEqual(web["fitScore"], 0)
                    self.assertNotIn("coding", web["selectionReason"].lower())

    def test_cross_field_beginner_preservation_and_negative_rejection_hygiene(self):
        # Lack-of-experience in discoveryPrompt must NOT erase a positive interest from industries
        preserved = discover_directions(
            {
                "industries": "finance",
                "discoveryPrompt": "I have no experience in finance.",
            },
            max_directions=12,
        )
        self.assertEqual(
            {t["theme"] for t in preserved["profileInsights"]["inferredThemes"]},
            {"Finance"},
        )
        fin_ok = next(d for d in preserved["directions"] if d["id"] == "data-storytelling-finance")
        self.assertGreater(fin_ok["fitScore"], 0)

        # Explicit negative rejection in discoveryPrompt must suppress cross-field leakage
        # into inferredThemes, positive overlap, scoring, selectionReason, and profileInsights
        rejected = discover_directions(
            {
                "industries": "finance",
                "discoveryPrompt": "I enjoy biology, but I do not want finance.",
            },
            max_directions=12,
        )
        self.assertEqual(
            {t["theme"] for t in rejected["profileInsights"]["inferredThemes"]},
            {"Science"},
        )
        fin_rej = next(d for d in rejected["directions"] if d["id"] == "data-storytelling-finance")
        self.assertEqual(fin_rej["fitScore"], 0)
        self.assertEqual(fin_rej["scoreBreakdown"]["interestAlignment"]["score"], 0)
        self.assertNotIn("inferred theme", fin_rej["selectionReason"].lower())

    def test_ten_scoring_policy_scenarios_and_profile_level_denominator_invariance(self):
        ai_skills = "Prompt writing, Basic automation, User research, Spreadsheet logic"
        sci_skills = "Research synthesis, Data cleaning"

        scenarios = [
            # 1. Unrelated explicit interest + skills matching one catalog direction -> 0% fit, skills visible
            (
                "1_unrelated_interest_plus_matching_skills",
                {"interests": ["Music"], "technicalSkills": ai_skills},
                "ai-productivity-tools",
                {"fit_exact": 0, "denom": 55, "skill_in_fit": False, "min_known": 4},
            ),
            # 2. Unrelated explicit interest + broad goal + matching skills -> modest 8% (6/80), skills withheld
            (
                "2_unrelated_interest_plus_broad_goal_plus_skills",
                {"interests": ["Music"], "goalTypes": ["Explore possibilities"], "technicalSkills": ai_skills},
                "ai-productivity-tools",
                {"fit_exact": 8, "denom": 80, "skill_in_fit": False, "min_known": 4},
            ),
            # 3. Relevant explicit interest + matching skills -> strong combined fit (38/55 = 69%)
            (
                "3_relevant_explicit_interest_plus_skills",
                {"interests": ["Artificial Intelligence"], "technicalSkills": ai_skills},
                "ai-productivity-tools",
                {"fit_exact": 69, "denom": 55, "skill_in_fit": True, "min_known": 4},
            ),
            # 4. Relevant inferred theme + matching skills -> conservative combined fit (22/55 = 40%)
            (
                "4_relevant_inferred_theme_plus_skills",
                {"discoveryPrompt": "I enjoy biology", "technicalSkills": sci_skills},
                "science-civic-research",
                {"fit_exact": 40, "denom": 55, "skill_in_fit": True, "min_known": 2},
            ),
            # 5. Relevant written goal + matching skills -> substantive goal + inferred theme + skills
            (
                "5_relevant_written_goal_plus_skills",
                {"shortTermGoals": "Analyze a public climate dataset", "technicalSkills": sci_skills},
                "science-civic-research",
                {"fit_min": 35, "denom": 80, "skill_in_fit": True, "min_known": 2},
            ),
            # 6. No directional evidence + skills only -> 0% fit, 0 denominator
            (
                "6_skills_only_no_directional_evidence",
                {"technicalSkills": ai_skills},
                "ai-productivity-tools",
                {"fit_exact": 0, "denom": 0, "skill_in_fit": False, "min_known": 4},
            ),
            # 7. No directional evidence + unrelated free text + skills -> 0% fit, uniform denominator
            (
                "7_unrelated_free_text_plus_skills",
                {"discoveryPrompt": "I ate pasta and walked my dog", "technicalSkills": ai_skills},
                "ai-productivity-tools",
                {"fit_exact": 0, "denom": 55, "skill_in_fit": False, "min_known": 4},
            ),
            # 8. Relevant explicit interest + no existing skills -> 51% (18/35)
            (
                "8_relevant_interest_no_skills",
                {"interests": ["Design"]},
                "ux-product-design",
                {"fit_exact": 51, "denom": 35, "skill_in_fit": False, "min_known": 0},
            ),
            # 9. Relevant concrete goal + no existing skills -> 52% (13/25)
            (
                "9_relevant_goal_no_skills",
                {"goalTypes": ["Start a business"]},
                "student-digital-products",
                {"fit_exact": 52, "denom": 25, "skill_in_fit": False, "min_known": 0},
            ),
            # 10. Multiple relevant signals + partial skill overlap -> 45% (36/80)
            (
                "10_multiple_relevant_signals_plus_partial_skills",
                {"interests": ["Design"], "goalTypes": ["Build a career"], "technicalSkills": "Wireframing"},
                "ux-product-design",
                {"fit_exact": 45, "denom": 80, "skill_in_fit": True, "min_known": 1},
            ),
        ]

        for label, profile, target_id, expected in scenarios:
            with self.subTest(scenario=label):
                result = discover_directions(profile, max_directions=12)
                # Strict profile-level denominator invariance across ALL 12 candidates
                denoms = {d["scoringMeta"]["effectiveDenominator"] for d in result["directions"]}
                self.assertEqual(
                    denoms,
                    {expected["denom"]},
                    msg=f"{label}: expected uniform denominator {expected['denom']}, got {denoms}",
                )

                target = next(d for d in result["directions"] if d["id"] == target_id)
                if "fit_exact" in expected:
                    self.assertEqual(target["fitScore"], expected["fit_exact"])
                if "fit_min" in expected:
                    self.assertGreaterEqual(target["fitScore"], expected["fit_min"])
                self.assertGreaterEqual(len(target["knownSkills"]), expected["min_known"])
                self.assertEqual(
                    target["scoreBreakdown"]["skillAlignment"]["includedInProfileFit"],
                    expected["skill_in_fit"],
                )

                # For skill-withheld cases, verify transparent transferable-skill communication
                if expected["min_known"] > 0 and not expected["skill_in_fit"] and expected["denom"] > 0:
                    self.assertIn(
                        "withheld from profile fit",
                        target["scoreBreakdown"]["skillAlignment"]["detail"].lower(),
                    )
                    if expected.get("fit_exact") == 0:
                        self.assertIn("transferable skill overlap", target["selectionReason"].lower())
                        self.assertIn("transferable-skill", target["analysis"]["summary"].lower())

    def test_concept_lexicon_cues_are_disjoint_across_all_ten_themes(self):
        seen: dict[str, str] = {}
        self.assertEqual(len(_CONCEPT_LEXICON), 10)
        for theme_name, cues in _CONCEPT_LEXICON:
            for cue in cues:
                key = cue.casefold()
                self.assertNotIn(
                    key,
                    seen,
                    msg=f"Cue '{cue}' duplicated between '{seen.get(key)}' and '{theme_name}'",
                )
                seen[key] = theme_name

    def test_cross_field_synonymous_rejection_blocks_all_ten_themes_and_twelve_directions(self):
        cases = [
            # (rejected_theme, profile, target_direction_ids, forbidden_overlap_word)
            (
                "Artificial Intelligence",
                {"discoveryPrompt": "I do not want chatgpt.", "industries": "machine learning and prompt writing"},
                ("ai-productivity-tools",),
                "machine",
            ),
            (
                "Technology",
                {"discoveryPrompt": "I do not want coding.", "industries": "software engineering"},
                ("indie-web-microtools",),
                "software",
            ),
            (
                "Design",
                {"discoveryPrompt": "I dislike wireframing.", "activities": "product design and figma interfaces"},
                ("ux-product-design",),
                "figma",
            ),
            (
                "Science",
                {"shortTermGoals": "I do not want biology.", "industries": "healthcare and climate"},
                ("science-civic-research",),
                "healthcare",
            ),
            (
                "Psychology",
                {"discoveryPrompt": "I hate psychology.", "longTermGoals": "behavioural user interviewing"},
                ("behavioral-product-research",),
                "behavioural",
            ),
            (
                "Finance",
                {"discoveryPrompt": "I don't want finance.", "industries": "accounting and budgets"},
                ("data-storytelling-finance",),
                "accounting",
            ),
            (
                "Business",
                {"discoveryPrompt": "I want to avoid consulting.", "goalOther": "operations and process mapping"},
                ("sustainable-ops-analytics",),
                "operations",
            ),
            (
                "Entrepreneurship",
                {"discoveryPrompt": "I am not interested in startups.", "shortTermGoals": "freelancing and digital products"},
                ("student-digital-products", "no-code-service-studio"),
                "freelancing",
            ),
            (
                "Writing",
                {"discoveryPrompt": "I dislike writing.", "activities": "journalism and documentation"},
                ("editorial-technical-writing",),
                "journalism",
            ),
            (
                "Content Creation",
                {"discoveryPrompt": "I do not want podcasting.", "longTermGoals": "youtube and video editing"},
                ("ai-content-automation", "community-creator-media"),
                "youtube",
            ),
        ]

        covered_directions: set[str] = set()
        for rejected_theme, profile, target_ids, forbidden_word in cases:
            with self.subTest(rejected_theme=rejected_theme):
                analysis = analyze_profile_language(
                    explicit_interests=[],
                    discovery_prompt=profile.get("discoveryPrompt", ""),
                    industries=profile.get("industries", ""),
                    activities=profile.get("activities", ""),
                    short_term_goals=profile.get("shortTermGoals", ""),
                    long_term_goals=profile.get("longTermGoals", ""),
                    goal_other=profile.get("goalOther", ""),
                )
                self.assertIn(rejected_theme, analysis.rejected_themes)
                self.assertNotIn(
                    rejected_theme,
                    {t["theme"] for t in analysis.inferred_themes},
                )
                all_pos_text = " ".join(analysis.positive_text_by_field.values()).lower()
                self.assertNotIn(forbidden_word, all_pos_text)

                result = discover_directions(profile, max_directions=12)
                denoms = {d["scoringMeta"]["effectiveDenominator"] for d in result["directions"]}
                self.assertEqual(len(denoms), 1)
                by_id = {d["id"]: d for d in result["directions"]}
                for direction_id in target_ids:
                    covered_directions.add(direction_id)
                    item = by_id[direction_id]
                    self.assertEqual(item["fitScore"], 0)
                    self.assertEqual(item["scoreBreakdown"]["interestAlignment"]["score"], 0)
                    self.assertIn("explicitly rejected", item["selectionReason"].lower())
                    self.assertTrue(
                        any("explicitly rejected" in u.lower() for u in item["uncertainties"])
                    )

        # Verify all 12 curated baseline directions were covered
        self.assertEqual(len(covered_directions), 12)

    def test_cross_field_coexistence_with_unrelated_positives_skills_goals_and_conflicts(self):
        # 1. Positive theme preserved while a different theme is rejected via synonym in another field
        mixed_bio = discover_directions(
            {
                "discoveryPrompt": "I dislike coding, although I enjoy biology.",
                "industries": "software engineering",
            },
            max_directions=12,
        )
        self.assertEqual(
            {t["theme"] for t in mixed_bio["profileInsights"]["inferredThemes"]},
            {"Science"},
        )
        by_id_bio = {d["id"]: d for d in mixed_bio["directions"]}
        self.assertGreater(by_id_bio["science-civic-research"]["fitScore"], 0)
        self.assertEqual(by_id_bio["indie-web-microtools"]["fitScore"], 0)

        mixed_writing = discover_directions(
            {
                "discoveryPrompt": "I don't want finance, but I enjoy writing.",
                "industries": "accounting and journalism",
            },
            max_directions=12,
        )
        self.assertEqual(
            {t["theme"] for t in mixed_writing["profileInsights"]["inferredThemes"]},
            {"Writing"},
        )
        by_id_writing = {d["id"]: d for d in mixed_writing["directions"]}
        self.assertGreater(by_id_writing["editorial-technical-writing"]["fitScore"], 0)
        self.assertEqual(by_id_writing["data-storytelling-finance"]["fitScore"], 0)

        # 2. Beginner gap coexists with positive unrelated interest across fields
        beginner_plus_pos = discover_directions(
            {
                "discoveryPrompt": "I have no experience in coding.",
                "industries": "healthcare",
            },
            max_directions=12,
        )
        self.assertEqual(
            {t["theme"] for t in beginner_plus_pos["profileInsights"]["inferredThemes"]},
            {"Science"},
        )
        sci_pos = next(d for d in beginner_plus_pos["directions"] if d["id"] == "science-civic-research")
        self.assertGreater(sci_pos["fitScore"], 0)

        # 3. Skills overlapping a rejected direction stay transferable-only (0% fit)
        skills_on_rejected = discover_directions(
            {
                "discoveryPrompt": "I do not want coding.",
                "industries": "software engineering",
                "technicalSkills": "HTML and CSS, JavaScript basics, Debugging, Problem scoping",
            },
            max_directions=12,
        )
        web_rej = next(d for d in skills_on_rejected["directions"] if d["id"] == "indie-web-microtools")
        self.assertEqual(web_rej["fitScore"], 0)
        self.assertEqual(len(web_rej["knownSkills"]), 4)
        self.assertFalse(web_rej["scoreBreakdown"]["skillAlignment"]["includedInProfileFit"])
        self.assertIn("explicitly rejected", web_rej["selectionReason"].lower())
        self.assertIn("transferable skill overlap", web_rej["selectionReason"].lower())
        # Rejected direction must never outrank non-rejected directions solely due to skill tie-breaking
        self.assertNotEqual(skills_on_rejected["directions"][0]["id"], "indie-web-microtools")
        self.assertEqual(skills_on_rejected["directions"][-1]["id"], "indie-web-microtools")

        # 4. Written goal contradicting an earlier industry preference
        goal_contradicts_industry = discover_directions(
            {
                "industries": "software engineering",
                "longTermGoals": "I do not want programming or web development.",
            },
            max_directions=12,
        )
        self.assertEqual(goal_contradicts_industry["profileInsights"]["inferredThemes"], [])
        web_contra = next(
            d for d in goal_contradicts_industry["directions"] if d["id"] == "indie-web-microtools"
        )
        self.assertEqual(web_contra["fitScore"], 0)

        # 5. Broad exploratory goal combined with explicit rejection never overrides primary rejection
        broad_plus_rej = discover_directions(
            {
                "discoveryPrompt": "I do not want finance.",
                "industries": "accounting",
                "goalTypes": ["Explore possibilities"],
            },
            max_directions=12,
        )
        denoms = {d["scoringMeta"]["effectiveDenominator"] for d in broad_plus_rej["directions"]}
        self.assertEqual(len(denoms), 1)
        fin_broad = next(d for d in broad_plus_rej["directions"] if d["id"] == "data-storytelling-finance")
        self.assertEqual(fin_broad["fitScore"], 0)
        self.assertIn("explicitly rejected", fin_broad["selectionReason"].lower())
        # Non-rejected exploratory direction still receives modest baseline above rejected direction
        ux_broad = next(d for d in broad_plus_rej["directions"] if d["id"] == "ux-product-design")
        self.assertGreater(ux_broad["fitScore"], fin_broad["fitScore"])

        # 6. Explicit interest chip contradicted by written rejection -> conservative 0% + conflict note
        chip_conflict = discover_directions(
            {
                "interests": ["Technology"],
                "discoveryPrompt": "I do not want coding.",
            },
            max_directions=12,
        )
        self.assertEqual(chip_conflict["profileInsights"]["explicitInterests"], ["Technology"])
        web_chip = next(d for d in chip_conflict["directions"] if d["id"] == "indie-web-microtools")
        self.assertEqual(web_chip["fitScore"], 0)
        self.assertEqual(web_chip["matchedInterests"], [])
        self.assertIn("conflicting profile signals", web_chip["analysis"]["caveat"].lower())
        self.assertTrue(
            any("conflicting profile signals" in u.lower() for u in web_chip["uncertainties"])
        )
        # Must not falsely claim the curated catalog lacked Technology when it was conflicted
        for direction in chip_conflict["directions"]:
            self.assertFalse(
                any("curated catalog could not directly match" in u.lower() for u in direction["uncertainties"]),
                f"Misleading unmatched-catalog wording on {direction['id']}: {direction['uncertainties']}",
            )

        # 7. HTTP endpoint verification for exact reproduced defect
        client = TestClient(app)
        resp = client.post(
            "/api/v1/discovery/directions",
            json={
                "profile": {
                    "discoveryPrompt": "I do not want coding.",
                    "industries": "software engineering",
                },
                "maxDirections": 12,
            },
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["mode"], "transparent-rules")
        self.assertEqual(data["profileInsights"]["inferredThemes"], [])
        web_http = next(d for d in data["directions"] if d["id"] == "indie-web-microtools")
        self.assertEqual(web_http["fitScore"], 0)
        self.assertEqual(web_http["scoreBreakdown"]["interestAlignment"]["score"], 0)


class GoalRejectionConsistencyTests(unittest.TestCase):
    """Comprehensive M4.1 release-gate tests for goal-rejection consistency."""

    # Map every baseline theme to a natural-language rejection prompt.
    THEME_REJECTION_PROMPTS: tuple[tuple[str, str], ...] = (
        ("Artificial Intelligence", "I do not want artificial intelligence."),
        ("Technology", "I do not want coding."),
        ("Design", "I do not want design."),
        ("Science", "I do not want science or biology."),
        ("Psychology", "I do not want psychology."),
        ("Finance", "I do not want finance."),
        ("Business", "I do not want business or operations."),
        ("Entrepreneurship", "I do not want entrepreneurship."),
        ("Writing", "I do not want writing."),
        ("Content Creation", "I do not want content creation."),
    )

    def test_all_ten_themes_and_twelve_directions_block_generic_goal_tags_when_primary_theme_rejected(self):
        catalog = load_catalog_dicts()
        self.assertEqual(len(catalog), 12)

        by_primary_theme: dict[str, list[dict]] = {}
        for item in catalog:
            by_primary_theme.setdefault(item["interestTags"][0], []).append(item)
        self.assertEqual(set(by_primary_theme.keys()), {t for t, _ in self.THEME_REJECTION_PROMPTS})

        covered_direction_ids: set[str] = set()
        tested_pairs = 0

        for theme_name, rejection_prompt in self.THEME_REJECTION_PROMPTS:
            target_items = by_primary_theme[theme_name]
            target_ids = {item["id"] for item in target_items}
            applicable_goal_tags = sorted(
                {goal_tag for item in target_items for goal_tag in item["goalTags"]}
            )
            self.assertTrue(applicable_goal_tags)

            for goal_tag in applicable_goal_tags:
                tested_pairs += 1
                with self.subTest(theme=theme_name, goal_tag=goal_tag):
                    res = discover_directions(
                        {
                            "discoveryPrompt": rejection_prompt,
                            "goalTypes": [goal_tag],
                        },
                        max_directions=12,
                    )
                    directions = res["directions"]
                    self.assertEqual(len(directions), 12)

                    # Strict profile-level denominator invariance across all 12 candidates.
                    denoms = {d["scoringMeta"]["effectiveDenominator"] for d in directions}
                    self.assertEqual(denoms, {25})

                    by_id = {d["id"]: d for d in directions}
                    ranks = {d["id"]: idx + 1 for idx, d in enumerate(directions)}

                    # Every primary-rejected direction must get 0% fit, empty matchedGoals/Interests,
                    # honest baseline-contrast rationale, and sit at the bottom of the ranking.
                    for item in target_items:
                        if goal_tag not in item["goalTags"]:
                            continue
                        did = item["id"]
                        covered_direction_ids.add(did)
                        d = by_id[did]
                        sb = d["scoreBreakdown"]

                        self.assertEqual(d["fitScore"], 0)
                        self.assertEqual(d["matchedGoals"], [])
                        self.assertEqual(d["matchedInterests"], [])
                        self.assertEqual(sb["goalAlignment"]["score"], 0)
                        self.assertEqual(sb["goalAlignment"]["max"], 25)
                        self.assertEqual(sb["goalAlignment"]["status"], "not_matched")
                        self.assertEqual(sb["interestAlignment"]["score"], 0)
                        self.assertIn("withheld generic goal tag alignment", sb["goalAlignment"]["detail"].lower())
                        self.assertNotIn(goal_tag, d["analysis"]["strengths"])
                        self.assertNotIn("supports your goal", d["analysis"]["summary"].lower())
                        self.assertIn("baseline contrast", d["selectionReason"].lower())
                        self.assertIn("explicitly rejected", d["selectionReason"].lower())
                        self.assertTrue(
                            any("explicitly rejected" in u.lower() for u in d["uncertainties"]),
                            f"Missing rejection uncertainty on {did}: {d['uncertainties']}",
                        )
                        self.assertGreater(
                            ranks[did],
                            12 - len(target_ids),
                            f"Rejected direction {did} ranked #{ranks[did]} instead of bottom {len(target_ids)}",
                        )

                    # At least one non-rejected direction sharing the same generic goal still scores > 0.
                    non_rejected_with_goal = [
                        by_id[c["id"]]
                        for c in catalog
                        if c["id"] not in target_ids and goal_tag in c["goalTags"]
                    ]
                    self.assertTrue(non_rejected_with_goal)
                    for other in non_rejected_with_goal:
                        self.assertGreater(other["fitScore"], 0)
                        self.assertIn(goal_tag, other["matchedGoals"])

        self.assertEqual(covered_direction_ids, {c["id"] for c in catalog})
        self.assertGreaterEqual(tested_pairs, 30)

    def test_rejection_preserves_unrelated_positive_themes_and_written_goals(self):
        # 1. Rejection + unrelated positive natural-language theme + generic goal
        #    (even when the positive theme is a secondary tag on the rejected direction!)
        res_design = discover_directions(
            {
                "discoveryPrompt": "I do not want coding, but I enjoy design.",
                "goalTypes": ["Create projects"],
            },
            max_directions=12,
        )
        denoms = {d["scoringMeta"]["effectiveDenominator"] for d in res_design["directions"]}
        self.assertEqual(denoms, {60})
        by_id = {d["id"]: d for d in res_design["directions"]}
        ranks = {d["id"]: idx + 1 for idx, d in enumerate(res_design["directions"])}

        ux = by_id["ux-product-design"]
        web = by_id["indie-web-microtools"]
        self.assertGreater(ux["fitScore"], 0)
        self.assertIn("Create projects", ux["matchedGoals"])
        self.assertLessEqual(ranks["ux-product-design"], 3)

        self.assertEqual(web["fitScore"], 0)
        self.assertEqual(web["matchedGoals"], [])
        self.assertEqual(web["matchedInterests"], [])
        self.assertEqual(web["scoreBreakdown"]["interestAlignment"]["score"], 0)
        self.assertEqual(web["scoreBreakdown"]["goalAlignment"]["score"], 0)
        self.assertEqual(ranks["indie-web-microtools"], 12)
        self.assertIn("explicitly rejected", web["selectionReason"].lower())

        # 2. Rejection + unrelated explicit interest chip + generic goal
        res_chip = discover_directions(
            {
                "interests": ["Design"],
                "discoveryPrompt": "I do not want coding.",
                "goalTypes": ["Create projects"],
            },
            max_directions=12,
        )
        self.assertEqual({d["scoringMeta"]["effectiveDenominator"] for d in res_chip["directions"]}, {60})
        by_id_chip = {d["id"]: d for d in res_chip["directions"]}
        ranks_chip = {d["id"]: idx + 1 for idx, d in enumerate(res_chip["directions"])}
        self.assertEqual(by_id_chip["ux-product-design"]["matchedInterests"], ["Design"])
        self.assertGreater(by_id_chip["ux-product-design"]["fitScore"], 50)
        web_chip = by_id_chip["indie-web-microtools"]
        self.assertEqual(web_chip["fitScore"], 0)
        self.assertEqual(web_chip["matchedInterests"], [])
        self.assertEqual(web_chip["matchedGoals"], [])
        self.assertEqual(ranks_chip["indie-web-microtools"], 12)
        self.assertFalse(
            any("curated catalog could not directly match" in u.lower() for u in web_chip["uncertainties"])
        )

        # 3. Rejection + positive specific written goal in another theme (Science) + generic goal
        res_written = discover_directions(
            {
                "discoveryPrompt": "I do not want coding.",
                "shortTermGoals": "Analyze public climate and biology datasets",
                "goalTypes": ["Build a career"],
            },
            max_directions=12,
        )
        self.assertEqual({d["scoringMeta"]["effectiveDenominator"] for d in res_written["directions"]}, {60})
        by_id_w = {d["id"]: d for d in res_written["directions"]}
        ranks_w = {d["id"]: idx + 1 for idx, d in enumerate(res_written["directions"])}
        sci = by_id_w["science-civic-research"]
        web_w = by_id_w["indie-web-microtools"]
        self.assertGreater(sci["fitScore"], 0)
        self.assertIn("Build a career", sci["matchedGoals"])
        self.assertEqual(ranks_w["science-civic-research"], 1)
        self.assertEqual(web_w["fitScore"], 0)
        self.assertEqual(web_w["matchedGoals"], [])
        self.assertEqual(ranks_w["indie-web-microtools"], 12)

    def test_contradictory_written_goal_and_explicit_chip_conflicts_reported_honestly(self):
        # 1. Written goal contradicts prompt rejection (without generic chips)
        res_no_chip = discover_directions(
            {
                "discoveryPrompt": "I do not want coding.",
                "shortTermGoals": "Build a JavaScript web app",
            },
            max_directions=12,
        )
        self.assertEqual({d["scoringMeta"]["effectiveDenominator"] for d in res_no_chip["directions"]}, {0})
        web_nc = next(d for d in res_no_chip["directions"] if d["id"] == "indie-web-microtools")
        self.assertEqual(web_nc["fitScore"], 0)
        self.assertEqual(web_nc["matchedGoals"], [])
        self.assertEqual(web_nc["scoreBreakdown"]["goalAlignment"]["score"], 0)
        self.assertEqual(res_no_chip["directions"][-1]["id"], "indie-web-microtools")
        self.assertIn("conflict", web_nc["selectionReason"].lower())
        self.assertIn("conflicting profile signals", web_nc["analysis"]["caveat"].lower())
        self.assertIn("conflicting profile signals", web_nc["analysis"]["summary"].lower())
        self.assertTrue(
            any("conflicting profile signals" in u.lower() for u in web_nc["uncertainties"])
        )

        # 2. Written goal contradicts prompt rejection WITH generic goal chip
        res_with_chip = discover_directions(
            {
                "discoveryPrompt": "I do not want coding.",
                "shortTermGoals": "Build a JavaScript web app",
                "goalTypes": ["Create projects"],
            },
            max_directions=12,
        )
        self.assertEqual({d["scoringMeta"]["effectiveDenominator"] for d in res_with_chip["directions"]}, {25})
        web_wc = next(d for d in res_with_chip["directions"] if d["id"] == "indie-web-microtools")
        self.assertEqual(web_wc["fitScore"], 0)
        self.assertEqual(web_wc["matchedGoals"], [])
        self.assertEqual(web_wc["scoreBreakdown"]["goalAlignment"]["score"], 0)
        self.assertEqual(res_with_chip["directions"][-1]["id"], "indie-web-microtools")
        self.assertIn("conflict", web_wc["selectionReason"].lower())
        self.assertIn("conflicting profile signals", web_wc["analysis"]["caveat"].lower())

        # 3. Reverse conflict: written goal rejects theme while industries mentions synonym + generic goal
        res_rev = discover_directions(
            {
                "industries": "financial analysis",
                "longTermGoals": "I do not want finance or accounting.",
                "goalTypes": ["Build a career"],
            },
            max_directions=12,
        )
        self.assertEqual({d["scoringMeta"]["effectiveDenominator"] for d in res_rev["directions"]}, {25})
        fin_rev = next(d for d in res_rev["directions"] if d["id"] == "data-storytelling-finance")
        self.assertEqual(fin_rev["fitScore"], 0)
        self.assertEqual(fin_rev["matchedGoals"], [])
        self.assertEqual(res_rev["directions"][-1]["id"], "data-storytelling-finance")
        self.assertIn("conflict", fin_rev["selectionReason"].lower())

        # 4. Explicit interest chip contradicts written rejection + generic goal chip
        res_chip_conflict = discover_directions(
            {
                "interests": ["Technology"],
                "discoveryPrompt": "I do not want coding.",
                "goalTypes": ["Create projects"],
            },
            max_directions=12,
        )
        self.assertEqual({d["scoringMeta"]["effectiveDenominator"] for d in res_chip_conflict["directions"]}, {60})
        web_cc = next(d for d in res_chip_conflict["directions"] if d["id"] == "indie-web-microtools")
        self.assertEqual(web_cc["fitScore"], 0)
        self.assertEqual(web_cc["matchedInterests"], [])
        self.assertEqual(web_cc["matchedGoals"], [])
        self.assertEqual(web_cc["scoreBreakdown"]["interestAlignment"]["score"], 0)
        self.assertEqual(web_cc["scoreBreakdown"]["goalAlignment"]["score"], 0)
        self.assertEqual(res_chip_conflict["directions"][-1]["id"], "indie-web-microtools")
        self.assertIn("conflicts with your written notes", web_cc["selectionReason"].lower())
        self.assertIn("conflicting profile signals", web_cc["analysis"]["caveat"].lower())
        self.assertTrue(
            any("conflicting profile signals" in u.lower() for u in web_cc["uncertainties"])
        )

    def test_rejection_with_multiple_generic_goals_skills_and_http_contract(self):
        # 1. Multiple generic goal chips + multiple rejected themes
        res_multi = discover_directions(
            {
                "discoveryPrompt": "I do not want coding or finance.",
                "goalTypes": [
                    "Build a career",
                    "Start a business",
                    "Create projects",
                    "Earn income",
                    "Explore possibilities",
                ],
            },
            max_directions=12,
        )
        self.assertEqual({d["scoringMeta"]["effectiveDenominator"] for d in res_multi["directions"]}, {25})
        bottom_two_ids = {d["id"] for d in res_multi["directions"][-2:]}
        self.assertEqual(bottom_two_ids, {"indie-web-microtools", "data-storytelling-finance"})
        for rejected_id in ("indie-web-microtools", "data-storytelling-finance"):
            d = next(x for x in res_multi["directions"] if x["id"] == rejected_id)
            self.assertEqual(d["fitScore"], 0)
            self.assertEqual(d["matchedGoals"], [])
            self.assertEqual(d["scoreBreakdown"]["goalAlignment"]["score"], 0)

        # 2. Rejection + unrelated existing skills + generic goal
        res_unrel_skills = discover_directions(
            {
                "discoveryPrompt": "I do not want coding.",
                "goalTypes": ["Create projects"],
                "technicalSkills": "Spreadsheet modeling, Data visualization",
            },
            max_directions=12,
        )
        self.assertEqual({d["scoringMeta"]["effectiveDenominator"] for d in res_unrel_skills["directions"]}, {45})
        web_us = next(d for d in res_unrel_skills["directions"] if d["id"] == "indie-web-microtools")
        self.assertEqual(web_us["fitScore"], 0)
        self.assertEqual(web_us["knownSkills"], [])
        self.assertEqual(web_us["matchedGoals"], [])
        self.assertEqual(res_unrel_skills["directions"][-1]["id"], "indie-web-microtools")

        # 3. Rejection + transferable matching skills on rejected direction + generic goal
        res_trans_skills = discover_directions(
            {
                "discoveryPrompt": "I do not want coding.",
                "goalTypes": ["Create projects"],
                "technicalSkills": "HTML and CSS, JavaScript basics, Debugging, Problem scoping",
            },
            max_directions=12,
        )
        self.assertEqual({d["scoringMeta"]["effectiveDenominator"] for d in res_trans_skills["directions"]}, {45})
        web_ts = next(d for d in res_trans_skills["directions"] if d["id"] == "indie-web-microtools")
        self.assertEqual(web_ts["fitScore"], 0)
        self.assertEqual(web_ts["matchedGoals"], [])
        self.assertEqual(len(web_ts["knownSkills"]), 4)
        self.assertEqual(web_ts["scoreBreakdown"]["skillAlignment"]["score"], 20)
        self.assertFalse(web_ts["scoreBreakdown"]["skillAlignment"]["includedInProfileFit"])
        self.assertEqual(res_trans_skills["directions"][-1]["id"], "indie-web-microtools")
        self.assertIn("explicitly rejected", web_ts["selectionReason"].lower())
        self.assertIn("transferable skill overlap", web_ts["selectionReason"].lower())

        # 4. Empty profile & broad exploratory baseline preserved
        empty_res = discover_directions({}, max_directions=12)
        self.assertTrue(all(d["fitScore"] == 0 for d in empty_res["directions"]))
        self.assertEqual({d["scoringMeta"]["effectiveDenominator"] for d in empty_res["directions"]}, {0})

        broad_res = discover_directions(
            {"goalTypes": ["Explore possibilities"], "weeklyHours": 8, "equipment": "full"},
            max_directions=12,
        )
        self.assertEqual({d["scoringMeta"]["effectiveDenominator"] for d in broad_res["directions"]}, {25})
        ux_broad = next(d for d in broad_res["directions"] if d["id"] == "ux-product-design")
        self.assertEqual(ux_broad["fitScore"], 24)
        self.assertEqual(ux_broad["scoreBreakdown"]["timeFeasibility"]["score"], 10)
        self.assertTrue(ux_broad["scoringMeta"]["executionFeasibilitySeparate"])

        # 5. Live HTTP contract check for exact reproduced defect
        client = TestClient(app)
        resp = client.post(
            "/api/v1/discovery/directions",
            json={
                "profile": {
                    "discoveryPrompt": "I do not want coding.",
                    "goalTypes": ["Create projects"],
                },
                "maxDirections": 12,
            },
        )
        self.assertEqual(resp.status_code, 200)
        payload = resp.json()
        self.assertEqual(payload["mode"], "transparent-rules")
        self.assertEqual({d["scoringMeta"]["effectiveDenominator"] for d in payload["directions"]}, {25})
        web_http = next(d for d in payload["directions"] if d["id"] == "indie-web-microtools")
        self.assertEqual(web_http["fitScore"], 0)
        self.assertEqual(web_http["matchedGoals"], [])
        self.assertEqual(web_http["scoreBreakdown"]["goalAlignment"]["score"], 0)
        self.assertEqual(payload["directions"][-1]["id"], "indie-web-microtools")
        self.assertIn("explicitly rejected", web_http["selectionReason"].lower())

    def test_multi_field_theme_provenance_collects_all_source_fields_and_written_goal_conflicts(self):
        # 1. Exact reproduced case: positive in discoveryPrompt, rejection in activities,
        #    and positive mention with the SAME cue in shortTermGoals.
        same_cue_profile = {
            "discoveryPrompt": "I enjoy coding.",
            "activities": "I do not want coding.",
            "shortTermGoals": "I want to build coding skills.",
        }
        lang_same = analyze_profile_language(
            explicit_interests=[],
            discovery_prompt=same_cue_profile["discoveryPrompt"],
            activities=same_cue_profile["activities"],
            short_term_goals=same_cue_profile["shortTermGoals"],
        )
        self.assertIn("Technology", lang_same.rejected_themes)
        self.assertIn("Technology", lang_same.conflicted_written_goal_themes)

        res_same = discover_directions(same_cue_profile, max_directions=12)
        web_same = next(d for d in res_same["directions"] if d["id"] == "indie-web-microtools")
        self.assertEqual(web_same["fitScore"], 0)
        self.assertIn("conflict", web_same["selectionReason"].lower())
        self.assertIn("conflicting profile signals", web_same["analysis"]["caveat"].lower())
        self.assertIn("conflicting profile signals", web_same["analysis"]["summary"].lower())
        self.assertTrue(
            any("conflicting profile signals" in u.lower() for u in web_same["uncertainties"])
        )

        # 2. Repeated identical cue across all 6 natural-language fields collects every field
        #    without losing later fields or duplicating matchedCues.
        lang_all_six = analyze_profile_language(
            explicit_interests=[],
            discovery_prompt="I enjoy coding.",
            industries="coding",
            activities="coding club",
            short_term_goals="practice coding",
            long_term_goals="lead coding work",
            goal_other="coding projects",
        )
        tech_entry = next(
            entry for entry in lang_all_six.inferred_themes if entry["theme"] == "Technology"
        )
        self.assertEqual(tech_entry["matchedCues"], ["coding"])
        self.assertEqual(
            set(tech_entry["_sourceFields"]),
            {
                "discoveryPrompt",
                "industries",
                "activities",
                "shortTermGoals",
                "longTermGoals",
                "goalOther",
            },
        )

        # 3. Overflow past 4 distinct cues in earlier fields still records written-goal field
        #    and detects written-goal conflict when rejected.
        lang_overflow = analyze_profile_language(
            explicit_interests=[],
            discovery_prompt="I like web development, app development, software engineering, and programming.",
            activities="I do not want coding.",
            short_term_goals="Build something in python.",
        )
        self.assertIn("Technology", lang_overflow.rejected_themes)
        self.assertIn("Technology", lang_overflow.conflicted_written_goal_themes)

        # 4. Reverse ordering of positive and negative signals across fields still detects
        #    written-goal contradictions reliably.
        reverse_cases = [
            (
                "negative_in_short_term_goals",
                {
                    "discoveryPrompt": "I enjoy coding.",
                    "activities": "coding club",
                    "shortTermGoals": "I do not want coding.",
                },
                "Technology",
                "indie-web-microtools",
            ),
            (
                "negative_in_prompt_positive_in_long_term_goals",
                {
                    "discoveryPrompt": "I do not want finance.",
                    "activities": "finance club",
                    "longTermGoals": "Work in finance.",
                },
                "Finance",
                "data-storytelling-finance",
            ),
            (
                "negative_in_activities_positive_in_goal_other",
                {
                    "activities": "I hate design.",
                    "goalOther": "Learn design.",
                },
                "Design",
                "ux-product-design",
            ),
        ]
        for label, prof, expected_theme, target_id in reverse_cases:
            with self.subTest(case=label):
                lang_rev = analyze_profile_language(
                    explicit_interests=[],
                    discovery_prompt=prof.get("discoveryPrompt", ""),
                    industries=prof.get("industries", ""),
                    activities=prof.get("activities", ""),
                    short_term_goals=prof.get("shortTermGoals", ""),
                    long_term_goals=prof.get("longTermGoals", ""),
                    goal_other=prof.get("goalOther", ""),
                )
                self.assertIn(expected_theme, lang_rev.rejected_themes)
                self.assertIn(expected_theme, lang_rev.conflicted_written_goal_themes)

                res_rev = discover_directions(prof, max_directions=12)
                target = next(d for d in res_rev["directions"] if d["id"] == target_id)
                self.assertEqual(target["fitScore"], 0)
                self.assertIn("conflict", target["selectionReason"].lower())
                self.assertIn("conflicting profile signals", target["analysis"]["caveat"].lower())

    def test_rejected_baseline_contrast_directions_replace_hands_on_actions_without_affecting_willing_or_non_rejected(self):
        catalog_by_id = {item["id"]: item for item in load_catalog_dicts()}

        # 1. Exact reproduced case: rejected Technology with skills and active device/time/budget constraints.
        profile_with_skills = {
            "discoveryPrompt": "I do not want coding.",
            "goalTypes": ["Create projects"],
            "technicalSkills": "HTML and CSS, JavaScript basics",
            "weeklyHours": 2,
            "equipment": "phone",
            "budget": "tight",
        }
        res_rejected = discover_directions(profile_with_skills, max_directions=12)
        denoms = {d["scoringMeta"]["effectiveDenominator"] for d in res_rejected["directions"]}
        self.assertEqual(len(denoms), 1)

        web = next(d for d in res_rejected["directions"] if d["id"] == "indie-web-microtools")
        web_catalog = catalog_by_id["indie-web-microtools"]
        # Preserve catalog identity and transferable skill info
        self.assertEqual(web["title"], web_catalog["title"])
        self.assertEqual(web["experiment"], web_catalog["experiment"])
        self.assertEqual(web["knownSkills"], ["HTML and CSS", "JavaScript basics"])
        self.assertEqual(web["fitScore"], 0)
        self.assertFalse(web["scoreBreakdown"]["skillAlignment"]["includedInProfileFit"])
        # Adapted experiment must NOT ask student to code/build HTML/JS
        web_exp_low = web["adaptedExperiment"].lower()
        self.assertIn("skip hands-on work", web_exp_low)
        self.assertIn("technology", web_exp_low)
        self.assertIn("transferable skills", web_exp_low)
        self.assertNotIn("html/js", web_exp_low)
        self.assertNotIn("single-screen student calculator", web_exp_low)
        # Next steps must NOT copy catalog coding steps or ask to practice rejected-direction skills
        joined_steps = " ".join(web["analysis"]["nextSteps"]).lower()
        for catalog_step in web_catalog["nextExplorationSteps"]:
            self.assertNotIn(catalog_step, web["analysis"]["nextSteps"])
        self.assertNotIn("practice debugging", joined_steps)
        self.assertIn("baseline contrast", joined_steps)
        self.assertIn("transferable skills", joined_steps)

        # 2. Non-rejected directions in the SAME response retain their exact concrete
        #    constraint-adapted experiments and ordinary actionable nextSteps.
        baseline_no_rejection = discover_directions(
            {
                "goalTypes": ["Create projects"],
                "technicalSkills": "HTML and CSS, JavaScript basics",
                "weeklyHours": 2,
                "equipment": "phone",
                "budget": "tight",
            },
            max_directions=12,
        )
        baseline_by_id = {d["id"]: d for d in baseline_no_rejection["directions"]}
        for direction in res_rejected["directions"]:
            if direction["id"] == "indie-web-microtools":
                continue
            self.assertEqual(
                direction["adaptedExperiment"],
                baseline_by_id[direction["id"]]["adaptedExperiment"],
                f"Non-rejected direction {direction['id']} lost its concrete adaptedExperiment",
            )
            self.assertEqual(
                direction["analysis"]["nextSteps"],
                baseline_by_id[direction["id"]]["analysis"]["nextSteps"],
            )

        # 3. Across all 10 rejected themes / 12 catalog directions, primary-rejected directions
        #    never emit catalog nextExplorationSteps or hands-on practice steps.
        for theme_name, rejection_prompt in self.THEME_REJECTION_PROMPTS:
            res_theme = discover_directions(
                {
                    "discoveryPrompt": rejection_prompt,
                    "goalTypes": ["Create projects"],
                    "equipment": "phone",
                    "budget": "tight",
                    "weeklyHours": 2,
                },
                max_directions=12,
            )
            for d in res_theme["directions"]:
                raw_item = catalog_by_id[d["id"]]
                if raw_item["interestTags"][0] == theme_name:
                    self.assertEqual(d["fitScore"], 0)
                    self.assertIn("skip hands-on work", d["adaptedExperiment"].lower())
                    self.assertNotEqual(d["adaptedExperiment"], raw_item["experiment"])
                    for raw_step in raw_item["nextExplorationSteps"]:
                        self.assertNotIn(raw_step, d["analysis"]["nextSteps"])
                    self.assertFalse(
                        any("through a small hands-on exercise tied to" in s.lower() for s in d["analysis"]["nextSteps"])
                    )

        # 4. Conflicted rejection uses conflict-clarification reflection instead of hands-on building.
        res_conflict = discover_directions(
            {
                "discoveryPrompt": "I do not want coding.",
                "shortTermGoals": "Build a JavaScript web app",
            },
            max_directions=12,
        )
        web_conf = next(d for d in res_conflict["directions"] if d["id"] == "indie-web-microtools")
        self.assertIn("clarifying the conflicting signals", web_conf["adaptedExperiment"].lower())
        self.assertTrue(
            any("clarify the profile conflict" in s.lower() for s in web_conf["analysis"]["nextSteps"])
        )

        # 5. Conditional willingness, double negatives, and uncertainty MUST NOT trigger
        #    rejection-aware contrast behavior; they retain concrete actionable experiments.
        willing_cases = [
            (
                "beginner_willing_to_learn",
                {
                    "discoveryPrompt": "I have no experience in finance, but I want to learn it.",
                    "weeklyHours": 2,
                    "equipment": "phone",
                    "budget": "tight",
                },
                "data-storytelling-finance",
                True,
            ),
            (
                "double_negative_not_rejected",
                {
                    "discoveryPrompt": "I don't dislike design.",
                    "weeklyHours": 2,
                    "equipment": "phone",
                    "budget": "tight",
                },
                "ux-product-design",
                False,
            ),
            (
                "uncertain_not_rejected",
                {
                    "discoveryPrompt": "I'm not sure about finance.",
                    "weeklyHours": 2,
                    "equipment": "phone",
                    "budget": "tight",
                },
                "data-storytelling-finance",
                False,
            ),
        ]
        for label, prof, target_id, expect_positive_fit in willing_cases:
            with self.subTest(case=label):
                res_w = discover_directions(prof, max_directions=12)
                target = next(d for d in res_w["directions"] if d["id"] == target_id)
                raw_target = catalog_by_id[target_id]
                if expect_positive_fit:
                    self.assertGreater(target["fitScore"], 0)
                self.assertNotIn("skip hands-on work", target["adaptedExperiment"].lower())
                self.assertNotIn("clarifying the conflicting signals", target["adaptedExperiment"].lower())
                self.assertEqual(
                    target["adaptedExperiment"],
                    build_adapted_experiment(
                        raw_target,
                        {
                            "equipment": "phone",
                            "budget": "tight",
                            "weekly_hours": 2,
                            "limitations": "",
                        },
                    ),
                )
                self.assertIn(raw_target["nextExplorationSteps"][0], target["analysis"]["nextSteps"])

    def test_m43_profile_insights_projections_and_direction_contrast_conflict_flags(self):
        # 1. Empty profile: empty rejectedThemes/conflicts, 0% fit, all contrast/conflict flags False
        empty_res = discover_directions({}, max_directions=12)
        self.assertEqual(empty_res["profileInsights"]["rejectedThemes"], [])
        self.assertEqual(empty_res["profileInsights"]["conflicts"], [])
        for direction in empty_res["directions"]:
            self.assertEqual(direction["fitScore"], 0)
            self.assertFalse(direction["isRejectedContrast"])
            self.assertFalse(direction["hasProfileConflict"])

        # 2. Pure rejection without conflict: rejectedThemes projected, only rejected primary flagged
        rej_res = discover_directions(
            {"discoveryPrompt": "I enjoy biology and visual storytelling, not coding."},
            max_directions=12,
        )
        rej_insights = rej_res["profileInsights"]
        self.assertEqual(rej_insights["conflicts"], [])
        self.assertEqual(len(rej_insights["rejectedThemes"]), 1)
        self.assertEqual(rej_insights["rejectedThemes"][0]["theme"], "Technology")
        self.assertEqual(rej_insights["rejectedThemes"][0]["scope"], "field")
        self.assertIn("coding", rej_insights["rejectedThemes"][0]["matchedCues"])

        by_id_rej = {d["id"]: d for d in rej_res["directions"]}
        self.assertTrue(by_id_rej["indie-web-microtools"]["isRejectedContrast"])
        self.assertFalse(by_id_rej["indie-web-microtools"]["hasProfileConflict"])
        self.assertEqual(by_id_rej["indie-web-microtools"]["fitScore"], 0)
        for did, direction in by_id_rej.items():
            if did != "indie-web-microtools":
                self.assertFalse(direction["isRejectedContrast"])
                self.assertFalse(direction["hasProfileConflict"])

        # 3. Explicit interest vs rejection conflict (including secondary-tag direction conflict)
        exp_conflict_res = discover_directions(
            {
                "interests": ["Science", "Technology"],
                "discoveryPrompt": "I do not want coding.",
            },
            max_directions=12,
        )
        exp_insights = exp_conflict_res["profileInsights"]
        self.assertEqual([r["theme"] for r in exp_insights["rejectedThemes"]], ["Technology"])
        self.assertEqual(len(exp_insights["conflicts"]), 1)
        c0 = exp_insights["conflicts"][0]
        self.assertEqual(c0["conflictId"], "explicit-interest-conflict:technology")
        self.assertEqual(c0["kind"], "explicit_interest_vs_rejection")
        self.assertEqual(c0["topic"], "Technology")
        self.assertTrue(c0["summary"])
        self.assertTrue(c0["clarificationQuestion"])

        by_id_exp = {d["id"]: d for d in exp_conflict_res["directions"]}
        # Primary rejected + conflicted
        self.assertTrue(by_id_exp["indie-web-microtools"]["isRejectedContrast"])
        self.assertTrue(by_id_exp["indie-web-microtools"]["hasProfileConflict"])
        # Secondary tag Technology conflicted, primary Science NOT rejected
        self.assertFalse(by_id_exp["science-civic-research"]["isRejectedContrast"])
        self.assertTrue(by_id_exp["science-civic-research"]["hasProfileConflict"])
        self.assertGreater(by_id_exp["science-civic-research"]["fitScore"], 0)

        # 4. Written goal vs rejection conflict via HTTP endpoint (and zero private keys)
        client = TestClient(app)
        http_resp = client.post(
            "/api/v1/discovery/directions",
            json={
                "profile": {
                    "discoveryPrompt": "I do not want coding.",
                    "shortTermGoals": "Build a Python web app.",
                },
                "maxDirections": 12,
            },
        )
        self.assertEqual(http_resp.status_code, 200)
        payload = http_resp.json()
        insights_http = payload["profileInsights"]
        self.assertEqual([r["theme"] for r in insights_http["rejectedThemes"]], ["Technology"])
        self.assertEqual(len(insights_http["conflicts"]), 1)
        self.assertEqual(insights_http["conflicts"][0]["kind"], "written_goal_vs_rejection")
        self.assertEqual(insights_http["conflicts"][0]["topic"], "Technology")
        web_http = next(d for d in payload["directions"] if d["id"] == "indie-web-microtools")
        self.assertTrue(web_http["isRejectedContrast"])
        self.assertTrue(web_http["hasProfileConflict"])
        self.assertEqual(web_http["fitScore"], 0)
        for key in insights_http:
            self.assertFalse(key.startswith("_"))
        for r in insights_http["rejectedThemes"]:
            self.assertFalse(any(k.startswith("_") for k in r))
        for c in insights_http["conflicts"]:
            self.assertFalse(any(k.startswith("_") for k in c))


if __name__ == "__main__":
    unittest.main()
