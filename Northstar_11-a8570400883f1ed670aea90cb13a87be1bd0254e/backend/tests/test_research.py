import unittest
from unittest.mock import AsyncMock, MagicMock, patch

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


if __name__ == "__main__":
    unittest.main()
