import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
from fastapi.testclient import TestClient

from app import catalog
from app.catalog import (
    CatalogLoadError,
    clear_catalog_cache,
    get_catalog_cache_info,
    load_catalog,
    load_catalog_dicts,
)
from app.main import create_app


class HttpClientLifecycleTests(unittest.TestCase):
    def test_shared_http_client_initializes_on_startup_and_closes_on_shutdown(self):
        app_instance = create_app()
        # No global or pre-startup client exists before lifespan startup.
        self.assertIsNone(app_instance.state.http_client)

        with TestClient(app_instance) as client:
            shared = app_instance.state.http_client
            self.assertIsInstance(shared, httpx.AsyncClient)
            self.assertFalse(shared.is_closed)

            health = client.get("/api/v1/health")
            self.assertEqual(health.status_code, 200)

        self.assertTrue(shared.is_closed)
        self.assertIsNone(app_instance.state.http_client)

    def test_multiple_app_instances_have_independent_lifecycles(self):
        app_a = create_app()
        app_b = create_app()

        with TestClient(app_a):
            client_a = app_a.state.http_client
            self.assertIsNotNone(client_a)
            self.assertIsNone(app_b.state.http_client)

            with TestClient(app_b):
                client_b = app_b.state.http_client
                self.assertIsNotNone(client_b)
                self.assertIsNot(client_a, client_b)
                self.assertFalse(client_a.is_closed)
                self.assertFalse(client_b.is_closed)

            # Closing app_b must not close app_a's client.
            self.assertTrue(client_b.is_closed)
            self.assertIsNone(app_b.state.http_client)
            self.assertFalse(client_a.is_closed)

        self.assertTrue(client_a.is_closed)
        self.assertIsNone(app_a.state.http_client)

    def test_startup_failure_leaves_state_clean(self):
        app_instance = create_app()
        with patch("app.main.httpx.AsyncClient", side_effect=RuntimeError("client init failed")):
            with self.assertRaisesRegex(RuntimeError, "client init failed"):
                with TestClient(app_instance):
                    pass

        self.assertIsNone(app_instance.state.http_client)

    def test_llm_and_tavily_reuse_shared_client_across_multiple_requests(self):
        app_instance = create_app()

        llm_response = MagicMock()
        llm_response.raise_for_status.return_value = None
        llm_response.json.return_value = {
            "choices": [
                {
                    "message": {
                        "content": json.dumps(
                            {
                                "analyses": [
                                    {
                                        "id": "ai-tools",
                                        "summary": "Shared client LLM summary.",
                                        "strengths": ["AI interest"],
                                        "nextSteps": ["Try a small tool."],
                                        "caveat": "Exploratory only.",
                                    }
                                ]
                            }
                        )
                    }
                }
            ]
        }

        tavily_response = MagicMock()
        tavily_response.raise_for_status.return_value = None
        tavily_response.json.return_value = {
            "results": [
                {
                    "title": "Shared Client Source",
                    "url": "https://example.org/shared",
                    "content": "Useful snippet returned via shared AsyncClient.",
                    "score": 0.9,
                    "published_date": "2026-04-01",
                }
            ]
        }

        async def route_post(url, *args, **kwargs):
            if url.endswith("/chat/completions"):
                return llm_response
            if url.endswith("/search"):
                return tavily_response
            raise AssertionError(f"Unexpected URL: {url}")

        env = {
            "LLM_ENABLED": "true",
            "LLM_API_KEY": "test-llm-key",
            "LLM_MODEL": "gpt-test",
            "LLM_TIMEOUT_SECONDS": "17",
            "RESEARCH_ENABLED": "true",
            "RESEARCH_PROVIDER": "tavily",
            "RESEARCH_API_KEY": "test-tavily-key",
            "RESEARCH_TIMEOUT_SECONDS": "19",
        }
        rec_payload = {
            "profile": {"interests": ["Artificial Intelligence"]},
            "opportunities": [
                {
                    "id": "ai-tools",
                    "title": "AI productivity tools",
                    "description": "Build AI tools.",
                    "interestTags": ["Artificial Intelligence"],
                    "goalTags": ["Create projects"],
                    "skills": ["Python"],
                }
            ],
        }

        with TestClient(app_instance) as client:
            shared_client = app_instance.state.http_client
            self.assertIsNotNone(shared_client)

            with (
                patch.dict(os.environ, env, clear=False),
                patch.object(shared_client, "post", new=AsyncMock(side_effect=route_post)) as mock_post,
                patch("app.llm.httpx.AsyncClient", side_effect=AssertionError("Should not create new LLM client")),
                patch("app.research.httpx.AsyncClient", side_effect=AssertionError("Should not create new Tavily client")),
            ):
                r1 = client.post("/api/v1/recommendations", json=rec_payload)
                r2 = client.post("/api/v1/recommendations", json=rec_payload)
                s1 = client.post("/api/v1/research/search", json={"query": "student ai skills 2026"})
                s2 = client.post("/api/v1/research/search", json={"query": "student ux skills 2026"})

            self.assertEqual(r1.status_code, 200)
            self.assertEqual(r1.json()["mode"], "llm-assisted")
            self.assertEqual(r2.status_code, 200)
            self.assertEqual(s1.status_code, 200)
            self.assertEqual(s1.json()["sources"][0]["title"], "Shared Client Source")
            self.assertEqual(s2.status_code, 200)

            self.assertEqual(mock_post.await_count, 4)
            # Verify per-request timeouts are forwarded on shared client calls.
            self.assertEqual(mock_post.await_args_list[0].kwargs["timeout"], 17.0)
            self.assertEqual(mock_post.await_args_list[2].kwargs["timeout"], 19.0)


class CatalogCachingTests(unittest.TestCase):
    def setUp(self):
        clear_catalog_cache()

    def tearDown(self):
        clear_catalog_cache()

    def test_repeated_discovery_calls_hit_catalog_cache_without_rereading_disk(self):
        app_instance = create_app()
        client = TestClient(app_instance)

        with patch(
            "app.catalog._read_and_validate_catalog",
            wraps=catalog._read_and_validate_catalog,
        ) as spy_read:
            for _ in range(3):
                resp = client.post(
                    "/api/v1/discovery/directions",
                    json={"profile": {"interests": ["Design"]}, "maxDirections": 4},
                )
                self.assertEqual(resp.status_code, 200)
                self.assertEqual(len(resp.json()["directions"]), 4)

        self.assertEqual(spy_read.call_count, 1)
        info = get_catalog_cache_info()
        self.assertEqual(info["misses"], 1)
        self.assertEqual(info["hits"], 2)
        self.assertEqual(info["entries"], 1)

    def test_mutating_loaded_catalog_results_does_not_corrupt_cache(self):
        first = load_catalog()
        original_skill = first[0].skills[0]
        first[0].skills.append("Mutated Skill")

        second = load_catalog()
        self.assertNotIn("Mutated Skill", second[0].skills)
        self.assertEqual(second[0].skills[0], original_skill)

        dicts = load_catalog_dicts()
        dicts[0]["title"] = "Tampered Title"
        fresh_dicts = load_catalog_dicts()
        self.assertNotEqual(fresh_dicts[0]["title"], "Tampered Title")

    def test_catalog_cache_invalidates_on_file_update_and_reports_failures(self):
        sample = load_catalog()[0].model_dump()

        with tempfile.TemporaryDirectory() as tmpdir:
            custom_path = Path(tmpdir) / "catalog.json"
            sample["id"] = "v1-direction"
            sample["title"] = "Version 1 Direction"
            custom_path.write_text(json.dumps([sample]), encoding="utf-8")

            first = load_catalog(custom_path)
            self.assertEqual(first[0].id, "v1-direction")

            # Update file content & size -> cache must invalidate automatically.
            sample["id"] = "v2-direction-updated"
            sample["title"] = "Version 2 Updated Direction Title"
            custom_path.write_text(json.dumps([sample]), encoding="utf-8")

            second = load_catalog(custom_path)
            self.assertEqual(second[0].id, "v2-direction-updated")

            # Corrupt file -> must raise CatalogLoadError instead of returning stale cache.
            custom_path.write_text("{broken json", encoding="utf-8")
            with self.assertRaises(CatalogLoadError):
                load_catalog(custom_path)

            # Delete file -> must raise CatalogLoadError instead of returning stale cache.
            custom_path.unlink()
            with self.assertRaises(CatalogLoadError):
                load_catalog(custom_path)


if __name__ == "__main__":
    unittest.main()
