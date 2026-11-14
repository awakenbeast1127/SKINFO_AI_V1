from __future__ import annotations

from typing import Any

import httpx


class ResearchProviderError(Exception):
    """Raised when a research provider returns an unusable response."""


class TavilyResearchProvider:
    """Small provider adapter; provider-specific details stay out of route handlers."""

    def __init__(self, api_key: str, base_url: str = "https://api.tavily.com", timeout: float = 25):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    async def search(
        self,
        query: str,
        max_results: int = 5,
        topic: str = "general",
        time_range: str | None = None,
    ) -> list[dict[str, Any]]:
        payload: dict[str, Any] = {
            "api_key": self.api_key,
            "query": query,
            "topic": topic,
            "search_depth": "advanced",
            "max_results": max_results,
            "include_answer": False,
            "include_raw_content": False,
        }
        if time_range:
            payload["time_range"] = time_range

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(f"{self.base_url}/search", json=payload)
            response.raise_for_status()
            data = response.json()

        results = data.get("results")
        if not isinstance(results, list):
            raise ResearchProviderError("Research provider response did not contain a results list.")

        normalised: list[dict[str, Any]] = []
        for item in results:
            if not isinstance(item, dict):
                continue
            url = item.get("url")
            title = item.get("title")
            content = item.get("content")
            if not all(isinstance(value, str) and value.strip() for value in (url, title, content)):
                continue
            normalised.append({
                "title": title.strip(),
                "url": url.strip(),
                "snippet": content.strip(),
                "score": item.get("score") if isinstance(item.get("score"), (int, float)) else None,
                "publishedDate": item.get("published_date") if isinstance(item.get("published_date"), str) else None,
                "sourceDomain": item.get("url").split("/")[2] if "://" in item.get("url", "") else None,
            })
        return normalised
