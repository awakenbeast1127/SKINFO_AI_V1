# Skinfo AI backend — research intelligence milestone

FastAPI service for profile-aware opportunity ranking and an optional live research search endpoint.

## Run locally

From this folder in PowerShell:

1. Activate your existing virtual environment.
2. Install dependencies: `python -m pip install -r requirements.txt`
3. Copy `.env.example` to `.env` if you have not already done so.
4. Start the API: `python -m uvicorn app.main:app --reload --port 8000`
5. Open API docs: http://localhost:8000/docs

## Live research configuration

The research endpoint uses a provider adapter. The first adapter supports Tavily Search.

1. Create a Tavily API key in your Tavily account.
2. Put it in `backend/.env` as `RESEARCH_API_KEY=...`.
3. Set `RESEARCH_ENABLED=true`.
4. Keep `RESEARCH_PROVIDER=tavily` and the default base URL unless you intentionally use a compatible endpoint.
5. Restart the backend.

Never put provider keys in frontend JavaScript, commit a real `.env`, or paste a secret into chat.

## Endpoints

- `GET /api/v1/health` — reports whether optional LLM and research settings are configured (never returns keys).
- `POST /api/v1/recommendations` — profile-aware heuristic ranking with optional LLM explanation.
- `POST /api/v1/research/search` — retrieves source records for a supplied research query.

Example research request:

```json
{
  "query": "2026 AI workflow automation opportunities for small businesses",
  "max_results": 5,
  "topic": "general",
  "time_range": "year"
}
```

The search endpoint returns a title, URL, snippet, provider relevance score when supplied, publication date when supplied, and source domain.

## Important evidence rules

Search results are leads, not verified conclusions. A provider relevance score is not a truth score. Skinfo AI must not treat snippets alone as proof of market demand, competitor strength, salary, revenue, or career outcomes. Future analysis should cross-check independent sources, retain publication dates and citations, distinguish sourced facts from inference, and state uncertainty.

This milestone deliberately exposes research as a separate endpoint. It does not yet automatically run searches for every opportunity or combine search results with the LLM. That integration should follow after the provider endpoint is configured and tested, to avoid silently making paid searches or presenting unverified claims as facts.

## Tests

Run from this folder:

```powershell
python -m unittest discover -s tests -v
```
