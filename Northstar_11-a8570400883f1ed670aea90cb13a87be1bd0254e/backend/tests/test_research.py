import os
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
from fastapi.testclient import TestClient

from app.main import app
from app.research import ResearchProviderError, TavilyResearchProvider


class ResearchProviderTests(unittest.IsolatedAsyncioTestCase):
    async def test_normalises_source_records(self):
        provider = TavilyResearchProvider("test-key")
        response = MagicMock()
        response.json.return_value = {
            "results": [
                {
                    "title": "Example report",
                    "url": "https://example.org/report",
                    "content": "A useful source snippet.",
                    "score": 0.91,
                    "published_date": "2026-10-01",
                },
                {"title": "Incomplete record", "url": "https://example.org"},
                "not-a-record",
            ]
        }
        response.raise_for_status.return_value = None
        client = MagicMock()
        client.post = AsyncMock(return_value=response)

        with patch("app.research.httpx.AsyncClient") as client_factory:
            client_factory.return_value.__aenter__ = AsyncMock(return_value=client)
            client_factory.return_value.__aexit__ = AsyncMock(return_value=False)
            results = await provider.search("test query", max_results=3, time_range="year")

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["title"], "Example report")
        self.assertEqual(results[0]["sourceDomain"], "example.org")
        self.assertEqual(results[0]["score"], 0.91)
        self.assertEqual(client.post.await_args.kwargs["json"]["time_range"], "year")

    async def test_rejects_unexpected_response_shape(self):
        provider = TavilyResearchProvider("test-key")
        response = MagicMock()
        response.json.return_value = {"answer": "not a source list"}
        response.raise_for_status.return_value = None
        client = MagicMock()
        client.post = AsyncMock(return_value=response)

        with patch("app.research.httpx.AsyncClient") as client_factory:
            client_factory.return_value.__aenter__ = AsyncMock(return_value=client)
            client_factory.return_value.__aexit__ = AsyncMock(return_value=False)
            with self.assertRaises(ResearchProviderError):
                await provider.search("test query")


class ResearchEndpointHttpTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_search_returns_503_when_research_disabled(self):
        with patch.dict(os.environ, {"RESEARCH_ENABLED": "false", "RESEARCH_API_KEY": ""}, clear=False):
            response = self.client.post("/api/v1/research/search", json={"query": "student ai skills 2026"})
        self.assertEqual(response.status_code, 503)

    def test_search_returns_normalised_sources_when_configured(self):
        env = {"RESEARCH_ENABLED": "true", "RESEARCH_PROVIDER": "tavily", "RESEARCH_API_KEY": "test-tavily-key"}
        mock_sources = [
            {
                "title": "AI Career Guide",
                "url": "https://example.org/ai-guide",
                "snippet": "Python and prompt literacy are helpful entry skills.",
                "score": 0.88,
                "publishedDate": "2026-05-01",
                "sourceDomain": "example.org",
            }
        ]
        with patch.dict(os.environ, env, clear=False), patch("app.main.TavilyResearchProvider.search", new=AsyncMock(return_value=mock_sources)):
            response = self.client.post("/api/v1/research/search", json={"query": "student ai skills 2026", "max_results": 3})

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["provider"], "tavily")
        self.assertEqual(len(data["sources"]), 1)
        self.assertIn("evidence_note", data)

    def test_search_maps_timeout_and_upstream_errors(self):
        env = {"RESEARCH_ENABLED": "true", "RESEARCH_PROVIDER": "tavily", "RESEARCH_API_KEY": "test-tavily-key"}
        with patch.dict(os.environ, env, clear=False), patch("app.main.TavilyResearchProvider.search", new=AsyncMock(side_effect=httpx.TimeoutException("timed out"))):
            timeout_resp = self.client.post("/api/v1/research/search", json={"query": "student ai skills 2026"})
        self.assertEqual(timeout_resp.status_code, 504)

        upstream_response = httpx.Response(429, request=httpx.Request("POST", "https://api.tavily.com/search"))
        with patch.dict(os.environ, env, clear=False), patch("app.main.TavilyResearchProvider.search", new=AsyncMock(side_effect=httpx.HTTPStatusError("rate limit", request=upstream_response.request, response=upstream_response))):
            rate_resp = self.client.post("/api/v1/research/search", json={"query": "student ai skills 2026"})
        self.assertEqual(rate_resp.status_code, 502)


if __name__ == "__main__":
    unittest.main()
