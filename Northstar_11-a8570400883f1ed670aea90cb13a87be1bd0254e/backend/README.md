# Skinfo AI Backend

FastAPI service providing curated direction discovery, profile-aware opportunity ranking (with optional LLM enrichment), optional live web research via Tavily, and deterministic evidence evaluation.

## Endpoints

- `GET /api/v1/health` — returns service status, version, and whether optional LLM and research providers are configured (never returns keys; exempt from rate limiting).
- `POST /api/v1/discovery/directions` — ranks diverse, curated directions from the shared 12-direction catalog (`shared/directions-catalog.json`) with fit scores, rationale, and explicit uncertainties.
- `POST /api/v1/recommendations` — profile-aware heuristic ranking with optional LLM explanation enrichment.
- `POST /api/v1/research/search` — retrieves normalized source records for a supplied research query (requires live research configuration).
- `POST /api/v1/research/evaluate` — independently assesses source metadata, categories, preliminary claim corroboration, caveats, and research gaps.

## Local Development Setup

From `Northstar_11-a8570400883f1ed670aea90cb13a87be1bd0254e/backend`:

1. Create or activate a Python 3.12+ virtual environment.
2. Install dependencies:
   ```bash
   python -m pip install -r requirements.txt
   ```
3. Copy `.env.example` to `.env` if you have not already done so:
   ```bash
   cp .env.example .env
   ```
4. Start the API locally:
   ```bash
   python -m uvicorn app.main:app --reload --port 8000
   ```
5. Verify locally:
   - Health endpoint: `http://localhost:8000/api/v1/health`
   - OpenAPI docs: `http://localhost:8000/docs`

## Docker Build and Run (Host-Agnostic)

Because the backend packages the shared directions catalog at `shared/directions-catalog.json`, build `backend/Dockerfile` from the **application root** (`Northstar_11-a8570400883f1ed670aea90cb13a87be1bd0254e/`), not from inside `backend/`. The application-root `.dockerignore` excludes secrets, `.env` files, virtual environments, caches, tests, frontend files, Git metadata, and local archives from the build context.

### Build the image

```bash
cd Northstar_11-a8570400883f1ed670aea90cb13a87be1bd0254e
docker build -f backend/Dockerfile -t skinfo-backend .
```

### Run the container

Pass runtime configuration via environment variables or a runtime `--env-file` (never bake `.env` or secrets into the image):

```bash
docker run --rm -p 8000:8000 \
  -e PORT=8000 \
  -e CORS_ALLOW_ORIGINS=https://<your-github-username>.github.io \
  -e LOG_FORMAT=json \
  skinfo-backend
```

Key container behaviors:
- Runs as a non-root user (`skinfo`, UID/GID `10001`).
- Respects the hosting platform's `PORT` environment variable (defaults to `8000`).
- Runs a single Uvicorn worker with `exec` so `SIGTERM` triggers clean FastAPI lifespan shutdown (closing the shared `httpx.AsyncClient`).
- Packages `shared/directions-catalog.json` at `/app/shared/directions-catalog.json` and sets `SKINFO_CATALOG_PATH=/app/shared/directions-catalog.json` (which also matches the default relative lookup from `/app/backend/app`).

## Environment Variables

All backend environment variables are documented in [`backend/.env.example`](./.env.example). None are strictly required for baseline discovery and heuristic recommendations; optional integrations stay disabled until explicitly enabled and configured.

| Variable | Required | Default | Allowed / Notes |
| --- | --- | --- | --- |
| `PORT` | Optional (container) | `8000` | Port bound by Uvicorn inside Docker (`0.0.0.0:$PORT`). |
| `SKINFO_CATALOG_PATH` | Optional | `<app-root>/shared/directions-catalog.json` | Container sets `/app/shared/directions-catalog.json`. |
| `CORS_ALLOW_ORIGINS` | Recommended in prod | `http://localhost:5173,http://127.0.0.1:5173,http://localhost:5174,http://127.0.0.1:5174` | Comma-separated browser origins (scheme + host + optional port, **no path**). |
| `LLM_ENABLED` | Optional | `false` | `true`/`false`. Enables optional LLM explanation enrichment. |
| `LLM_API_KEY` | When `LLM_ENABLED=true` | *(empty)* | Server-side secret only. |
| `LLM_BASE_URL` | Optional | `https://api.openai.com/v1` | Must be `https://` or local `http://` loopback (`localhost`, `127.0.0.1`, `::1`). |
| `LLM_MODEL` | When `LLM_ENABLED=true` | *(empty)* | Model identifier for the OpenAI-compatible chat completions API. |
| `LLM_TIMEOUT_SECONDS` | Optional | `30` | Float clamped to `1.0..120.0`. |
| `RESEARCH_ENABLED` | Optional | `false` | `true`/`false`. Enables live Tavily web research. |
| `RESEARCH_PROVIDER` | Optional | `tavily` | Supported provider adapter: `tavily`. |
| `RESEARCH_API_KEY` | When `RESEARCH_ENABLED=true` | *(empty)* | Server-side secret only. |
| `RESEARCH_BASE_URL` | Optional | `https://api.tavily.com` | Must be `https://` or local `http://` loopback. |
| `RESEARCH_TIMEOUT_SECONDS` | Optional | `25` | Float clamped to `1.0..120.0`. |
| `RATE_LIMIT_ENABLED` | Optional | `true` | `true`/`false`. Enables per-IP sliding-window limits. |
| `RATE_LIMIT_RESEARCH_PER_MIN` | Optional | `10` | Requests/min per client IP (`1..10000`). |
| `RATE_LIMIT_RECOMMENDATIONS_PER_MIN` | Optional | `30` | Requests/min per client IP (`1..10000`). |
| `RATE_LIMIT_DISCOVERY_PER_MIN` | Optional | `60` | Requests/min per client IP (`1..10000`). |
| `RATE_LIMIT_EVALUATE_PER_MIN` | Optional | `60` | Requests/min per client IP (`1..10000`). |
| `TRUST_PROXY_HEADERS` | Optional | `false` | Keep `false` unless behind a trusted reverse proxy. |
| `TRUSTED_PROXY_IPS` | When `TRUST_PROXY_HEADERS=true` | *(empty — fail-closed)* | Comma-separated IPv4/IPv6 addresses or CIDRs of trusted reverse proxies. |
| `MAX_REQUEST_BODY_BYTES` | Optional | `131072` (128 KB) | Enforced for both `Content-Length` and chunked bodies (`1024..10485760`). |
| `LOG_LEVEL` | Optional | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR`, or `CRITICAL`. |
| `LOG_FORMAT` | Optional | `text` | `text` (local) or `json` (recommended for production log aggregators). |

## API Key Configuration and Secret Management

- Store `LLM_API_KEY` and `RESEARCH_API_KEY` exclusively in your hosting platform's secret manager or runtime environment variables — never in frontend JavaScript, never in GitHub Actions `vars`, never baked into Docker images, and never committed to Git.
- To enable live web research with Tavily:
  1. Create an API key in your Tavily account.
  2. Set `RESEARCH_API_KEY` and `RESEARCH_ENABLED=true` in your runtime environment (keep `RESEARCH_PROVIDER=tavily` and the default `RESEARCH_BASE_URL` unless intentionally pointing to a compatible endpoint).
  3. Restart the service and confirm `GET /api/v1/health` returns `"researchConfigured": true`.
- `LLM_BASE_URL` and `RESEARCH_BASE_URL` reject non-HTTPS remote URLs and fall back to their defaults to avoid accidental credential transmission over plaintext HTTP.

## CORS Configuration

Set `CORS_ALLOW_ORIGINS` to the exact origin(s) serving the frontend, separated by commas. Browser `Origin` headers contain **scheme + host (+ non-default port) only** — do not append a repository path:

```text
CORS_ALLOW_ORIGINS=https://<your-github-username>.github.io
```

Multiple origins (for example, production GitHub Pages plus local Vite dev):

```text
CORS_ALLOW_ORIGINS=https://<your-github-username>.github.io,http://localhost:5173
```

`allow_credentials` is intentionally disabled (`false`) because this MVP API does not use cross-site cookies.

## Trusted Proxy Configuration and Safe Defaults

- By default, `TRUST_PROXY_HEADERS=false` and `TRUSTED_PROXY_IPS` is empty. Forwarded headers (`X-Forwarded-For`, `X-Real-IP`) are completely ignored so direct clients cannot spoof rate-limit buckets.
- Even if `TRUST_PROXY_HEADERS=true`, forwarded headers remain ignored (**fail-closed**) unless `TRUSTED_PROXY_IPS` is configured and the immediate socket peer IP (`request.client.host`) matches one of those IPs or CIDRs.
- When running behind a reverse proxy or load balancer, configure both variables:
  ```text
  TRUST_PROXY_HEADERS=true
  TRUSTED_PROXY_IPS=10.0.0.0/8,172.16.0.0/12
  ```
- **Deployment assumption:** Only include reverse proxies/load balancers directly in front of FastAPI that append the true external client IP to the right of `X-Forwarded-For` (or overwrite `X-Real-IP`). The backend peels trusted proxy hops **right-to-left** and validates every address with Python's `ipaddress` module, preventing leftmost-IP spoofing and malformed header injection.

## Rate Limiting and Single-Process Limitation

- Per-IP sliding-window rate limits protect every route except `GET /api/v1/health` (exempt). Exceeded requests receive HTTP `429` with `Retry-After`, `X-RateLimit-Limit`, `X-RateLimit-Remaining`, and a structured error body containing `detail` and `error.requestId`.
- Tracked IP keys are bounded in memory (`max_tracked_keys=4096`) to prevent unbounded memory growth under IP-flooding traffic.
- **Single-process limitation:** Rate limiting is stored **in memory** inside the single Python process. The Dockerfile runs a single Uvicorn worker for this reason. If you scale horizontally to multiple Uvicorn workers (`--workers > 1`) or multiple container replicas, each process maintains independent counters; distributed deployments should replace the in-memory store with a shared store such as Redis.

## Health Endpoint and Deployment Verification

After starting the service (locally or in a container), verify health, CORS, and discovery:

```bash
# 1. Health check (expect HTTP 200, X-Request-ID, security headers, no secrets)
curl -i https://<your-backend-host>/api/v1/health

# 2. CORS preflight check for your frontend origin
curl -i -X OPTIONS https://<your-backend-host>/api/v1/discovery/directions \
  -H "Origin: https://<your-github-username>.github.io" \
  -H "Access-Control-Request-Method: POST" \
  -H "Access-Control-Request-Headers: Content-Type"

# 3. Discovery smoke test (expect HTTP 200 with curated directions)
curl -i -X POST https://<your-backend-host>/api/v1/discovery/directions \
  -H "Content-Type: application/json" \
  -H "Origin: https://<your-github-username>.github.io" \
  -d '{"profile":{"interests":["Technology","Design"]}}'
```

## Production Logging Behavior

- Set `LOG_FORMAT=json` in production for structured JSON access logs on `skinfo.access` containing: `requestId`, `method`, `path`, `statusCode`, and `durationMs`.
- Every response includes `X-Request-ID` (validated if caller-supplied, or newly generated) plus defensive security headers (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store`).
- **Privacy & secret hygiene:** Logs intentionally omit API keys, `Authorization` headers, query strings, request bodies, and student profile fields. Unhandled server exceptions return a generic HTTP `500` JSON error with `detail` and `error.requestId` without exposing tracebacks or raw exception messages.

## Connecting the Deployed Backend to GitHub Pages

The GitHub Pages workflow (`.github/workflows/deploy.yml`) optionally injects `VITE_API_BASE_URL` into `npm run build` from a GitHub Actions **repository variable** (`vars.VITE_API_BASE_URL`).

1. Deploy the backend container to any container-capable host with HTTPS enabled and set:
   - `CORS_ALLOW_ORIGINS=https://<your-github-username>.github.io`
   - `LOG_FORMAT=json`
   - `TRUST_PROXY_HEADERS=true` and `TRUSTED_PROXY_IPS=<proxy-cidr>` (only if behind a known reverse proxy)
2. In your GitHub repository, open **Settings → Secrets and variables → Actions → Variables** and add a repository variable:
   - **Name:** `VITE_API_BASE_URL`
   - **Value:** `https://<your-backend-host>/api/v1`
   > **Important:** Include the `/api/v1` path suffix (for example, `https://api.example.com/api/v1`). `js/api.js` appends `/health`, `/discovery/directions`, `/recommendations`, `/research/search`, and `/research/evaluate` directly to this base URL. Never store API keys or secrets in `VITE_API_BASE_URL`.
3. Re-run the **Deploy Skinfo AI to GitHub Pages** workflow (`workflow_dispatch` or push to `master`).
4. **Fallback when unset:** If `VITE_API_BASE_URL` is not configured (or left empty), the workflow omits it from the build environment, the frontend builds with its default `/api/v1` base path, GitHub Pages continues deploying cleanly, and the opportunities page falls back automatically to the bundled 12-direction local catalog.

## Evidence Pipeline Rules

- Sources are research leads, not verified conclusions.
- `market_demand` is only assigned when a candidate demand phrase is accompanied by an observable empirical cue, such as a contextual adoption percentage, a quantified market/economic indicator, or survey/study reporting tied to a demand subject. Phrases such as “market opportunity” or “demand for” alone are not enough.
- Customer-problem, competitor, and emerging-trend categories use transparent phrase/word-boundary signals. A category match is a retrieval aid, not proof that the claim is true.
- Promotional rankings and vendor claims are flagged with an epistemic caveat.
- Metadata completeness and domain/date traceability are kept separate from factual confidence. Factual confidence remains `not_assessed`; Tavily's score is query relevance, not credibility or truth.
- Claim corroboration is conservative and lexical. A shared specific claim phrase or a matching metric with shared context may produce `preliminarily_corroborated` across distinct domains. Generic or specific vocabulary overlap without a matching claim is kept in `topic_overlaps`.
- Same-organization subdomains and syndicated/near-duplicate content do not count as independent corroboration. URL tracking parameters and trailing slashes are canonicalized for duplicate checks.
- Negation is excluded from positive content-token matching and obvious opposite polarity is not treated as corroboration. This simple heuristic does not understand nuanced language, paraphrases, or all contradictions.

## Important Limitations

The evidence pipeline does not inspect full articles, validate survey methodology, establish source credibility, or prove semantic agreement. Snippets can omit context. Human review and independent primary-source verification remain necessary. The research endpoint is currently separate from the frontend and recommendation pipeline; it does not automatically perform searches for every opportunity.

## Tests

Run from `Northstar_11-a8570400883f1ed670aea90cb13a87be1bd0254e/backend`:

```powershell
python -m unittest discover -s tests -v
```
