import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.catalog import CatalogLoadError, load_catalog
from app.discovery import discover_directions, select_diverse_directions
from app.main import app


EXPECTED_ONBOARDING_INTERESTS = {
    "Artificial Intelligence",
    "Technology",
    "Entrepreneurship",
    "Content Creation",
    "Design",
    "Finance",
    "Psychology",
    "Science",
    "Writing",
    "Business",
}


class CatalogTests(unittest.TestCase):
    def test_shared_catalog_loads_and_covers_all_onboarding_interests(self):
        items = load_catalog()
        ids = {item.id for item in items}
        covered_interests = {tag for item in items for tag in item.interestTags}

        self.assertGreaterEqual(len(items), 10)
        self.assertTrue({"ai-productivity-tools", "ai-content-automation", "student-digital-products"}.issubset(ids))
        self.assertTrue(EXPECTED_ONBOARDING_INTERESTS.issubset(covered_interests))

    def test_catalog_rejects_missing_malformed_or_duplicate_entries(self):
        with self.assertRaises(CatalogLoadError):
            load_catalog(Path("nonexistent-catalog-file.json"))

        with tempfile.TemporaryDirectory() as tmpdir:
            bad_json = Path(tmpdir) / "bad.json"
            bad_json.write_text("{not valid json", encoding="utf-8")
            with self.assertRaises(CatalogLoadError):
                load_catalog(bad_json)

            dup_json = Path(tmpdir) / "dup.json"
            sample = load_catalog()[0].model_dump()
            dup_json.write_text(json.dumps([sample, sample]), encoding="utf-8")
            with self.assertRaises(CatalogLoadError):
                load_catalog(dup_json)

            empty_json = Path(tmpdir) / "empty.json"
            empty_json.write_text("[]", encoding="utf-8")
            with self.assertRaises(CatalogLoadError):
                load_catalog(empty_json)

    def test_catalog_supports_skinfo_catalog_path_env_override(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            custom_path = Path(tmpdir) / "custom-catalog.json"
            sample = load_catalog()[0].model_dump()
            sample["id"] = "custom-env-direction"
            sample["title"] = "Custom Env Direction"
            custom_path.write_text(json.dumps([sample]), encoding="utf-8")

            with patch.dict(os.environ, {"SKINFO_CATALOG_PATH": str(custom_path)}, clear=False):
                items = load_catalog()
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0].id, "custom-env-direction")


class DiscoveryEngineTests(unittest.TestCase):
    def test_non_ai_profile_receives_relevant_directions_and_metadata(self):
        result = discover_directions(
            {
                "interests": ["Design", "Psychology"],
                "goalTypes": ["Build a career", "Explore possibilities"],
                "technicalSkills": "Wireframing",
                "weeklyHours": 6,
                "equipment": "full",
            },
            max_directions=6,
        )

        self.assertEqual(result["mode"], "transparent-rules")
        directions = result["directions"]
        self.assertEqual(len(directions), 6)
        top_ids = [d["id"] for d in directions[:3]]
        self.assertIn("ux-product-design", top_ids)
        self.assertIn("behavioral-product-research", top_ids)

        ux = next(d for d in directions if d["id"] == "ux-product-design")
        self.assertEqual(ux["origin"], "curated_baseline")
        self.assertIn("Wireframing", ux["knownSkills"])
        self.assertGreater(ux["fitScore"], 0)
        self.assertIn("scoringMeta", ux)
        self.assertIn("scoreBreakdown", ux)
        self.assertTrue(ux["selectionReason"])

    def test_diversity_selection_spans_multiple_clusters_without_narrowing_prematurely(self):
        result = discover_directions(
            {
                "interests": ["Artificial Intelligence"],
                "goalTypes": ["Create projects"],
            },
            max_directions=6,
        )

        summary = result["diversitySummary"]
        self.assertEqual(summary["selectedCount"], 6)
        self.assertGreaterEqual(summary["clusterCount"], 5)
        self.assertEqual(len(set(summary["distinctClustersRepresented"])), summary["clusterCount"])

    def test_select_diverse_directions_handles_empty_pool(self):
        selected, summary = select_diverse_directions([], 6)
        self.assertEqual(selected, [])
        self.assertEqual(summary["selectedCount"], 0)

    def test_uncertainties_distinguish_self_reported_interest_from_proven_ability(self):
        result = discover_directions(
            {
                "interests": ["Finance"],
                "goalTypes": ["Build a career"],
                "weeklyHours": 2,
                "equipment": "phone",
            },
            max_directions=4,
        )

        finance = next(d for d in result["directions"] if d["id"] == "data-storytelling-finance")
        joined = " ".join(finance["uncertainties"]).lower()
        self.assertIn("not proven ability", joined)
        self.assertIn("have not been demonstrated", joined)
        self.assertIn("device or weekly-time constraints", joined)
        self.assertIn("not been validated through research or a practical experiment", joined)

    def test_empty_profile_returns_zero_fit_scores_and_open_uncertainty(self):
        result = discover_directions({}, max_directions=4)
        self.assertEqual(len(result["directions"]), 4)
        for direction in result["directions"]:
            self.assertEqual(direction["fitScore"], 0)
            joined = " ".join(direction["uncertainties"]).lower()
            self.assertIn("no specific interests were provided", joined)

    def test_unmatched_custom_interest_generates_explicit_uncertainty(self):
        result = discover_directions(
            {
                "customInterests": ["Robotics"],
                "goalTypes": ["Create projects"],
            },
            max_directions=4,
        )

        for direction in result["directions"]:
            self.assertEqual(direction["matchedInterests"], [])
            self.assertNotIn("Strong profile alignment", direction["selectionReason"])
            self.assertIn("Supporting your goal".lower(), direction["selectionReason"].lower())
            joined = " ".join(direction["uncertainties"]).lower()
            self.assertIn("could not directly match your interest(s) (robotics)", joined)

    def test_selection_reason_marks_third_strong_interest_match_without_broadening_label(self):
        result = discover_directions(
            {
                "interests": ["Design", "Psychology", "Science"],
                "goalTypes": ["Build a career", "Create projects"],
            },
            max_directions=6,
        )

        strong_interest_dirs = [
            d for d in result["directions"] if d["matchedInterests"] and d["fitScore"] >= 60
        ]
        self.assertGreaterEqual(len(strong_interest_dirs), 3)
        for item in strong_interest_dirs:
            self.assertTrue(item["selectionReason"].startswith("Strong profile alignment"))

    def test_phone_only_tie_breaking_prefers_mobile_accessible_directions_without_changing_fit_score(self):
        result = discover_directions(
            {
                "weeklyHours": 2,
                "equipment": "phone",
            },
            max_directions=5,
        )

        for direction in result["directions"]:
            self.assertEqual(direction["fitScore"], 0)
            self.assertFalse(direction["resourceProfile"]["requiresComputer"])

    def test_duplicate_cluster_pass2_fills_remaining_slots_after_cluster_coverage(self):
        synthetic = [
            {"id": "a1", "domainCluster": "alpha", "fitScore": 90, "matchedInterests": ["AI"], "matchedGoals": [], "knownSkills": []},
            {"id": "a2", "domainCluster": "alpha", "fitScore": 85, "matchedInterests": ["AI"], "matchedGoals": [], "knownSkills": []},
            {"id": "b1", "domainCluster": "beta", "fitScore": 70, "matchedInterests": ["Design"], "matchedGoals": [], "knownSkills": []},
        ]

        selected, summary = select_diverse_directions(synthetic, max_directions=3)
        self.assertEqual([item["id"] for item in selected], ["a1", "b1", "a2"])
        self.assertEqual(summary["clusterCount"], 2)

    def test_industries_activities_and_goal_other_signals_work_in_discovery(self):
        result = discover_directions(
            {
                "industries": "healthcare",
                "activities": "journalism",
                "goalOther": "climate data reporting",
            },
            max_directions=6,
        )

        top = result["directions"][0]
        self.assertGreater(top["fitScore"], 0)
        self.assertEqual(top["matchedInterests"], [])
        self.assertNotIn("Strong profile alignment", top["selectionReason"])
        self.assertIn("context from your industries or activities", top["selectionReason"])


class DiscoveryEndpointHttpTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_discovery_endpoint_returns_diverse_directions(self):
        response = self.client.post(
            "/api/v1/discovery/directions",
            json={
                "profile": {
                    "interests": ["Science", "Writing"],
                    "goalTypes": ["Explore possibilities"],
                },
                "maxDirections": 5,
            },
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["mode"], "transparent-rules")
        self.assertIn("disclaimer", data)
        self.assertEqual(len(data["directions"]), 5)
        self.assertGreaterEqual(data["diversitySummary"]["clusterCount"], 4)
        top_ids = [d["id"] for d in data["directions"][:3]]
        self.assertTrue("science-civic-research" in top_ids or "editorial-technical-writing" in top_ids)

    def test_discovery_endpoint_validates_max_directions_bounds(self):
        too_low = self.client.post("/api/v1/discovery/directions", json={"profile": {}, "maxDirections": 0})
        too_high = self.client.post("/api/v1/discovery/directions", json={"profile": {}, "maxDirections": 13})
        self.assertEqual(too_low.status_code, 422)
        self.assertEqual(too_high.status_code, 422)

    def test_discovery_endpoint_maps_catalog_error_to_500(self):
        with patch("app.main.discover_directions", side_effect=CatalogLoadError("Missing catalog")):
            response = self.client.post("/api/v1/discovery/directions", json={"profile": {}})
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()["detail"], "Missing catalog")

    def test_discovery_endpoint_exposes_explicit_response_model_in_openapi(self):
        schema_resp = self.client.get("/openapi.json")
        self.assertEqual(schema_resp.status_code, 200)
        openapi = schema_resp.json()
        route_schema = openapi["paths"]["/api/v1/discovery/directions"]["post"]["responses"]["200"]["content"]["application/json"]["schema"]
        self.assertIn("DiscoveryResponse", route_schema.get("$ref", ""))
        self.assertIn("DiscoveryResponse", openapi["components"]["schemas"])


if __name__ == "__main__":
    unittest.main()
