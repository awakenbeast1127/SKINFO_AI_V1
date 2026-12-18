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
- `POST /api/v1/research/evaluate` — independently assesses source metadata, categories, preliminary claim matches, and research gaps.

## Evidence pipeline rules

- Sources are research leads, not verified conclusions.
- `market_demand` is only assigned when a candidate demand phrase is accompanied by an observable empirical cue, such as a contextual adoption percentage, a quantified market/economic indicator, or survey/study reporting tied to a demand subject. Phrases such as “market opportunity” or “demand for” alone are not enough.
- Customer-problem, competitor, and emerging-trend categories use transparent phrase/word-boundary signals. A category match is a retrieval aid, not proof that the claim is true.
- Promotional rankings and vendor claims are flagged with an epistemic caveat.
- Metadata completeness and domain/date traceability are kept separate from factual confidence. Factual confidence remains `not_assessed`; Tavily's score is query relevance, not credibility or truth.
- Claim corroboration is conservative and lexical. A shared specific claim phrase or a matching metric with shared context may produce `preliminarily_corroborated` across distinct domains. Generic or specific vocabulary overlap without a matching claim is kept in `topic_overlaps`.
- Same-organization subdomains and syndicated/near-duplicate content do not count as independent corroboration. URL tracking parameters and trailing slashes are canonicalized for duplicate checks.
- Negation is excluded from positive content-token matching and obvious opposite polarity is not treated as corroboration. This simple heuristic does not understand nuanced language, paraphrases, or all contradictions.

## Important limitations

The evidence pipeline does not inspect full articles, validate survey methodology, establish source credibility, or prove semantic agreement. Snippets can omit context. Human review and independent primary-source verification remain necessary. The research endpoint is currently separate from the frontend and recommendation pipeline; it does not automatically perform searches for every opportunity.

## Tests

Run from this folder:

```powershell
python -m unittest discover -s tests -v
```
