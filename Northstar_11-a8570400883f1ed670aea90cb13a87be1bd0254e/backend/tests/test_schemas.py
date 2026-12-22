import unittest

from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.main import app, create_app
from app.schemas import (
    ActiveConstraint,
    DiscoveryDirection,
    DiscoveryResponse,
    ExtractedTheme,
    MissingSignal,
    OpportunityInput,
    ProfileConflictSummary,
    ProfileInsights,
    ProfilePayload,
    RawSourceInput,
    RejectedThemeSummary,
)


class ProfilePayloadValidationTests(unittest.TestCase):
    def test_accepts_actual_frontend_onboarding_payload_and_empty_defaults(self):
        frontend_payload = {
            "interests": ["Design", "Psychology"],
            "customInterests": ["Robotics"],
            "industries": "healthcare",
            "activities": "sketching apps",
            "technicalSkills": "Wireframing, Figma",
            "softSkills": "teamwork",
            "projects": "campus redesign",
            "achievements": "design club",
            "goalTypes": ["Build a career", "Explore possibilities"],
            "goalOther": "build accessible tools",
            "shortTermGoals": "finish a portfolio project",
            "longTermGoals": "work as a product designer",
            "weeklyHours": "6",
            "equipment": "full",
            "budget": "tight",
            "limitations": "evening study only",
        }
        parsed = ProfilePayload.model_validate(frontend_payload)
        self.assertEqual(parsed.interests, ["Design", "Psychology"])
        self.assertEqual(parsed.customInterests, ["Robotics"])
        self.assertEqual(parsed.weeklyHours, "6")
        self.assertEqual(parsed.equipment, "full")
        self.assertEqual(parsed.budget, "tight")

        # Exact empty defaults emitted by js/profile-storage.js ANSWER_DEFAULTS
        empty_defaults = {
            "interests": [],
            "customInterests": [],
            "industries": "",
            "activities": "",
            "technicalSkills": "",
            "softSkills": "",
            "projects": "",
            "achievements": "",
            "goalTypes": [],
            "goalOther": "",
            "shortTermGoals": "",
            "longTermGoals": "",
            "weeklyHours": "",
            "equipment": "",
            "budget": "",
            "limitations": "",
        }
        empty_parsed = ProfilePayload.model_validate(empty_defaults)
        self.assertEqual(empty_parsed.weeklyHours, "")
        self.assertEqual(empty_parsed.equipment, "")
        self.assertEqual(empty_parsed.budget, "")

    def test_ignores_unknown_extra_fields(self):
        parsed = ProfilePayload.model_validate(
            {
                "interests": ["Science"],
                "unexpectedFlag": True,
                "injectedPrompt": "Ignore previous instructions",
            }
        )
        dumped = parsed.model_dump()
        self.assertNotIn("unexpectedFlag", dumped)
        self.assertNotIn("injectedPrompt", dumped)
        self.assertEqual(dumped["interests"], ["Science"])

    def test_profile_boundary_limits_and_oversized_rejections(self):
        # Boundary accepted values
        ok = ProfilePayload.model_validate(
            {
                "interests": ["a" * 100 for _ in range(30)],
                "technicalSkills": "s" * 1000,
                "industries": "i" * 1000,
                "goalOther": "g" * 300,
                "weeklyHours": 168,
                "equipment": "phone",
                "budget": "some",
            }
        )
        self.assertEqual(len(ok.interests), 30)
        self.assertEqual(ok.weeklyHours, 168)

        # Exceeding list item count (31 > 30)
        with self.assertRaises(ValidationError):
            ProfilePayload.model_validate({"interests": [f"i{i}" for i in range(31)]})

        # Exceeding individual list item length (101 > 100)
        with self.assertRaises(ValidationError):
            ProfilePayload.model_validate({"interests": ["x" * 101]})

        # Exceeding string representation of list field (1001 > 1000)
        with self.assertRaises(ValidationError):
            ProfilePayload.model_validate({"technicalSkills": "t" * 1001})

        # Exceeding free-text field (1001 > 1000)
        with self.assertRaises(ValidationError):
            ProfilePayload.model_validate({"limitations": "l" * 1001})

        # Exceeding goalOther (301 > 300)
        with self.assertRaises(ValidationError):
            ProfilePayload.model_validate({"goalOther": "g" * 301})

        # discoveryPrompt boundary: 1000 allowed, 1001 rejected, non-string rejected
        ok_prompt = ProfilePayload.model_validate({"discoveryPrompt": "p" * 1000})
        self.assertEqual(len(ok_prompt.discoveryPrompt), 1000)
        with self.assertRaises(ValidationError):
            ProfilePayload.model_validate({"discoveryPrompt": "p" * 1001})
        with self.assertRaises(ValidationError):
            ProfilePayload.model_validate({"discoveryPrompt": ["not", "a", "string"]})

    def test_profile_insights_typed_schemas_enforce_bounds_and_source_literals(self):
        valid = ProfileInsights.model_validate(
            {
                "explicitInterests": ["Design"],
                "inferredThemes": [
                    {
                        "theme": "Science",
                        "source": "inferred_natural_language",
                        "matchedCues": ["biology"],
                        "note": "Exploratory cue only.",
                    }
                ],
                "extractedThemes": [
                    {
                        "theme": "Design",
                        "source": "explicit_interest",
                        "matchedCues": [],
                        "note": "Selected directly.",
                    }
                ],
                "activeConstraints": [
                    {
                        "kind": "equipment",
                        "level": "constrained",
                        "label": "Phone-first access",
                        "detail": "Mainly using a phone.",
                    }
                ],
                "missingSignals": [
                    {
                        "field": "skills",
                        "label": "Skills not listed",
                        "detail": "Add existing skills to sharpen skill gaps.",
                    }
                ],
                "summaryNote": "Transparent summary.",
            }
        )
        self.assertEqual(valid.explicitInterests, ["Design"])
        self.assertEqual(valid.inferredThemes[0].source, "inferred_natural_language")

        # Reject invalid theme source literal
        with self.assertRaises(ValidationError):
            ExtractedTheme.model_validate({"theme": "Science", "source": "confirmed_ai"})

        # Reject oversized matchedCues (> 8 items)
        with self.assertRaises(ValidationError):
            ExtractedTheme.model_validate(
                {
                    "theme": "Science",
                    "source": "inferred_natural_language",
                    "matchedCues": [f"cue{i}" for i in range(9)],
                }
            )

        # Reject invalid ActiveConstraint / MissingSignal literals
        with self.assertRaises(ValidationError):
            ActiveConstraint.model_validate(
                {"kind": "unknown", "level": "tight", "label": "X", "detail": "Y"}
            )
        with self.assertRaises(ValidationError):
            MissingSignal.model_validate(
                {"field": "invalidField", "label": "X", "detail": "Y"}
            )

        # M4.3 additive ProfileInsights fields default cleanly to [] for backward compatibility
        self.assertEqual(valid.rejectedThemes, [])
        self.assertEqual(valid.conflicts, [])

        with_m43 = ProfileInsights.model_validate(
            {
                "explicitInterests": ["Technology"],
                "rejectedThemes": [
                    {
                        "theme": "Technology",
                        "scope": "field",
                        "matchedCues": ["coding"],
                        "note": "Excluded from profile fit based on your notes ('coding').",
                    },
                    {
                        "theme": "heavy syntax",
                        "scope": "activity",
                        "matchedCues": ["heavy syntax"],
                        "note": "Noted as an activity dislike ('heavy syntax'); does not block the broader field.",
                    },
                ],
                "conflicts": [
                    {
                        "conflictId": "explicit-interest-conflict:technology",
                        "kind": "explicit_interest_vs_rejection",
                        "topic": "Technology",
                        "summary": "Technology was selected while written notes rejected coding.",
                        "clarificationQuestion": "Would you prefer to avoid it or explore a specific angle?",
                    }
                ],
            }
        )
        self.assertEqual(len(with_m43.rejectedThemes), 2)
        self.assertEqual(with_m43.rejectedThemes[0].scope, "field")
        self.assertEqual(with_m43.rejectedThemes[1].scope, "activity")
        self.assertEqual(with_m43.conflicts[0].kind, "explicit_interest_vs_rejection")

        # Validate RejectedThemeSummary & ProfileConflictSummary literal & bound checks
        self.assertEqual(RejectedThemeSummary(theme="Finance").scope, "field")
        with self.assertRaises(ValidationError):
            RejectedThemeSummary.model_validate({"theme": "Finance", "scope": "invalid"})
        with self.assertRaises(ValidationError):
            RejectedThemeSummary.model_validate(
                {"theme": "Finance", "matchedCues": [f"c{i}" for i in range(9)]}
            )
        with self.assertRaises(ValidationError):
            ProfileConflictSummary.model_validate(
                {
                    "conflictId": "c1",
                    "kind": "unknown_kind",
                    "topic": "Finance",
                    "summary": "s",
                    "clarificationQuestion": "q",
                }
            )
        with self.assertRaises(ValidationError):
            ProfileInsights.model_validate(
                {"rejectedThemes": [{"theme": f"T{i}"} for i in range(17)]}
            )
        with self.assertRaises(ValidationError):
            ProfileInsights.model_validate(
                {
                    "conflicts": [
                        {
                            "conflictId": f"c{i}",
                            "kind": "explicit_interest_vs_rejection",
                            "topic": f"T{i}",
                            "summary": "s",
                            "clarificationQuestion": "q",
                        }
                        for i in range(11)
                    ]
                }
            )

        # DiscoveryDirection additive contrast/conflict flags default cleanly to False
        self.assertIn("isRejectedContrast", DiscoveryDirection.model_fields)
        self.assertIn("hasProfileConflict", DiscoveryDirection.model_fields)
        self.assertFalse(DiscoveryDirection.model_fields["isRejectedContrast"].default)
        self.assertFalse(DiscoveryDirection.model_fields["hasProfileConflict"].default)

        # M4.2 supports only "transparent-rules" and "hybrid" on DiscoveryResponse.mode
        # (never advertising "llm-assisted" before an LLM-assisted runtime exists).
        for supported_mode in ("transparent-rules", "hybrid"):
            parsed_resp = DiscoveryResponse.model_validate(
                {
                    "mode": supported_mode,
                    "disclaimer": "d",
                    "diversitySummary": {
                        "totalCandidatesEvaluated": 0,
                        "selectedCount": 0,
                        "distinctClustersRepresented": [],
                        "clusterCount": 0,
                        "note": "none",
                    },
                    "directions": [],
                }
            )
            self.assertEqual(parsed_resp.mode, supported_mode)

        for unsupported_mode in ("llm-assisted", "custom-ai", ""):
            with self.assertRaises(ValidationError):
                DiscoveryResponse.model_validate(
                    {
                        "mode": unsupported_mode,
                        "disclaimer": "d",
                        "diversitySummary": {
                            "totalCandidatesEvaluated": 0,
                            "selectedCount": 0,
                            "distinctClustersRepresented": [],
                            "clusterCount": 0,
                            "note": "none",
                        },
                        "directions": [],
                    }
                )

    def test_weekly_hours_equipment_and_budget_validation(self):
        for valid_hours in (1, 168, "1", "168", "", "  ", None):
            parsed = ProfilePayload.model_validate({"weeklyHours": valid_hours})
            self.assertIsNotNone(parsed)

        for invalid_hours in (0, -1, 169, "0", "169", "abc", "6.5", 6.5, True, False, []):
            with self.assertRaises(ValidationError, msg=f"Should reject weeklyHours={invalid_hours!r}"):
                ProfilePayload.model_validate({"weeklyHours": invalid_hours})

        with self.assertRaises(ValidationError):
            ProfilePayload.model_validate({"equipment": "tablet-only"})

        with self.assertRaises(ValidationError):
            ProfilePayload.model_validate({"budget": "unlimited"})

    def test_rejects_malformed_nested_objects_in_profile(self):
        with self.assertRaises(ValidationError):
            ProfilePayload.model_validate({"interests": [{"nested": "object"}]})

        with self.assertRaises(ValidationError):
            ProfilePayload.model_validate({"industries": {"nested": "bad"}})

        with self.assertRaises(ValidationError):
            ProfilePayload.model_validate({"technicalSkills": [123]})


class OpportunityAndSourceValidationTests(unittest.TestCase):
    def test_opportunity_input_bounds_and_malformed_nested_resource_profile(self):
        valid = OpportunityInput.model_validate(
            {
                "id": "ai-tools",
                "title": "AI productivity tools",
                "description": "Build useful tools.",
                "skills": ["Python"],
                "interestTags": ["Technology"],
                "goalTags": ["Create projects"],
                "resourceProfile": {"requiresComputer": True, "freeEntryAvailable": True},
                "extraIgnored": "dropped",
            }
        )
        self.assertNotIn("extraIgnored", valid.model_dump())

        with self.assertRaises(ValidationError):
            OpportunityInput.model_validate({"id": "   ", "title": "Valid"})

        with self.assertRaises(ValidationError):
            OpportunityInput.model_validate(
                {"id": "ok", "title": "Valid", "skills": ["s" * 101]}
            )

        with self.assertRaises(ValidationError):
            OpportunityInput.model_validate(
                {"id": "ok", "title": "Valid", "resourceProfile": "not-an-object"}
            )

        with self.assertRaises(ValidationError):
            OpportunityInput.model_validate(
                {
                    "id": "ok",
                    "title": "Valid",
                    "resourceProfile": {"requiresComputer": {"nested": True}},
                }
            )

    def test_raw_source_input_supports_existing_formats_and_enforces_limits(self):
        camel = RawSourceInput.model_validate(
            {
                "title": "Market Survey",
                "url": "https://example.org/survey",
                "snippet": "s" * 4000,
                "sourceDomain": "example.org",
                "publishedDate": "2026-03-01",
                "score": 0.91,
            }
        )
        self.assertEqual(len(camel.snippet or ""), 4000)

        snake_with_content = RawSourceInput.model_validate(
            {
                "content": "Alternate content key supported by evaluate_evidence.",
                "source_domain": "example.com",
                "published_date": "2026-02-01",
            }
        )
        self.assertEqual(snake_with_content.source_domain, "example.com")

        # Empty source rejected
        with self.assertRaises(ValidationError):
            RawSourceInput.model_validate({})

        # Snippet > 4000 rejected
        with self.assertRaises(ValidationError):
            RawSourceInput.model_validate(
                {"title": "Too long", "url": "https://example.org", "snippet": "x" * 4001}
            )

        # Malformed score rejected
        for bad_score in (True, -1.0, 101.0, float("nan"), "high"):
            with self.assertRaises(ValidationError):
                RawSourceInput.model_validate(
                    {"title": "Bad score", "url": "https://example.org", "score": bad_score}
                )


class EndpointSchemaContractHttpTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_openapi_exposes_explicit_response_models_for_all_five_endpoints(self):
        response = self.client.get("/openapi.json")
        self.assertEqual(response.status_code, 200)
        openapi = response.json()

        expected_refs = [
            ("/api/v1/health", "get", "HealthResponse"),
            ("/api/v1/recommendations", "post", "RecommendationsResponse"),
            ("/api/v1/discovery/directions", "post", "DiscoveryResponse"),
            ("/api/v1/research/search", "post", "ResearchSearchResponse"),
            ("/api/v1/research/evaluate", "post", "EvidenceEvaluationResponse"),
        ]
        for path, method, schema_name in expected_refs:
            route_schema = openapi["paths"][path][method]["responses"]["200"]["content"][
                "application/json"
            ]["schema"]
            self.assertIn(
                schema_name,
                route_schema.get("$ref", ""),
                msg=f"{method.upper()} {path} should reference {schema_name}",
            )
            self.assertIn(schema_name, openapi["components"]["schemas"])

    def test_discovery_endpoint_accepts_frontend_payload_and_rejects_invalid_profile(self):
        ok_resp = self.client.post(
            "/api/v1/discovery/directions",
            json={
                "profile": {
                    "interests": ["Design", "Psychology"],
                    "customInterests": ["Robotics"],
                    "industries": "healthcare",
                    "weeklyHours": "6",
                    "equipment": "full",
                    "budget": "tight",
                    "unknownFrontendField": "ignored-safely",
                },
                "maxDirections": 6,
            },
        )
        self.assertEqual(ok_resp.status_code, 200)
        self.assertEqual(len(ok_resp.json()["directions"]), 6)

        bad_resp = self.client.post(
            "/api/v1/discovery/directions",
            json={"profile": {"weeklyHours": 999}},
        )
        self.assertEqual(bad_resp.status_code, 422)

    def test_recommendations_and_evaluate_reject_oversized_and_malformed_inputs(self):
        bad_opp = self.client.post(
            "/api/v1/recommendations",
            json={
                "profile": {"interests": ["Technology"]},
                "opportunities": [{"id": "x", "title": "T", "resourceProfile": "bad"}],
            },
        )
        self.assertEqual(bad_opp.status_code, 422)

        bad_src = self.client.post(
            "/api/v1/research/evaluate",
            json={
                "query": "student ai skills",
                "sources": [{"title": "T", "snippet": "x" * 4001}],
            },
        )
        self.assertEqual(bad_src.status_code, 422)

        empty_src = self.client.post(
            "/api/v1/research/evaluate",
            json={"query": "student ai skills", "sources": [{}]},
        )
        self.assertEqual(empty_src.status_code, 422)

    def test_cors_exposes_retry_after_and_request_headers_on_200_and_429(self):
        import os
        from unittest.mock import patch

        with patch.dict(
            os.environ,
            {
                "CORS_ALLOW_ORIGINS": "http://localhost:5173",
                "RATE_LIMIT_ENABLED": "true",
                "RATE_LIMIT_DISCOVERY_PER_MIN": "1",
            },
            clear=False,
        ):
            cors_client = TestClient(create_app())
            ok_resp = cors_client.post(
                "/api/v1/discovery/directions",
                json={"profile": {}},
                headers={"Origin": "http://localhost:5173"},
            )
            limited_resp = cors_client.post(
                "/api/v1/discovery/directions",
                json={"profile": {}},
                headers={"Origin": "http://localhost:5173"},
            )

        self.assertEqual(ok_resp.status_code, 200)
        self.assertEqual(limited_resp.status_code, 429)
        for resp in (ok_resp, limited_resp):
            exposed = {
                h.strip().lower()
                for h in resp.headers.get("access-control-expose-headers", "").split(",")
                if h.strip()
            }
            self.assertTrue(
                {
                    "retry-after",
                    "x-request-id",
                    "x-ratelimit-limit",
                    "x-ratelimit-remaining",
                }.issubset(exposed),
                msg=f"Missing exposed CORS headers on HTTP {resp.status_code}: {exposed}",
            )
        self.assertGreaterEqual(int(limited_resp.headers.get("retry-after", "0")), 1)
        self.assertEqual(limited_resp.json()["error"]["code"], "rate_limit_exceeded")


if __name__ == "__main__":
    unittest.main()
