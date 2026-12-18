Skinfo AI backend — first intelligence milestone

This FastAPI service adds profile-aware opportunity ranking and optional LLM-generated explanations to the existing Vite prototype.

Run locally from this folder:
1. Create and activate a Python virtual environment.
2. Install dependencies with: pip install -r requirements.txt
3. Copy .env.example to .env.
4. Start the API with: uvicorn app.main:app --reload --port 8000

API docs: http://localhost:8000/docs

The service works without an LLM key using transparent rule-based ranking. To enable LLM-assisted explanations, set LLM_ENABLED=true, LLM_API_KEY, and LLM_MODEL in .env. LLM_BASE_URL defaults to an OpenAI-compatible /v1 API. Never put provider keys in frontend JavaScript or commit a real .env file.

Endpoints: GET /api/v1/health and POST /api/v1/recommendations.

Current limits: this milestone does not perform live web research, verify market demand, identify competitors, persist accounts, or generate a long-term progress dashboard. The API response explicitly discloses that live market research is not included.
