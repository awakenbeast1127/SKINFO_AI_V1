from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.catalog import CatalogLoadError
from app.config import APP_VERSION, Settings, get_settings
from app.discovery import discover_directions, discover_directions_with_providers
from app.evidence import evaluate_evidence
from app.intelligence import (
    DeterministicUnderstandingProvider,
    StudentUnderstandingProvider,
)
from app.llm import _llm_enrich, enrich_recommendations_with_llm
from app.middleware import (
    RequestContextMiddleware,
    RequestSizeLimitMiddleware,
    build_error_payload,
    error_logger,
    get_request_id,
    status_code_to_error_code,
)
from app.rate_limit import SlidingWindowRateLimiter, make_rate_limit_dependency
from app.research import ResearchProviderError, TavilyResearchProvider
from app.schemas import (
    DiscoveryRequest,
    DiscoveryResponse,
    EvidenceEvaluationRequest,
    EvidenceEvaluationResponse,
    HealthResponse,
    RecommendationRequest,
    RecommendationsResponse,
    ResearchRequest,
    ResearchSearchResponse,
)
from app.scoring import _profile_signals, _score_opportunity

_DEFAULT_DISCOVER_DIRECTIONS = discover_directions


def _get_settings() -> dict[str, Any]:
    return get_settings().as_dict()


def _get_shared_http_client(request: Request) -> httpx.AsyncClient | None:
    client = getattr(request.app.state, "http_client", None)
    if client is not None and not getattr(client, "is_closed", False):
        return client
    return None


@asynccontextmanager
async def _app_lifespan(application: FastAPI) -> AsyncIterator[None]:
    client: httpx.AsyncClient | None = None
    try:
        client = httpx.AsyncClient(
            limits=httpx.Limits(
                max_connections=50,
                max_keepalive_connections=20,
            ),
        )
        application.state.http_client = client
        yield
    finally:
        application.state.http_client = None
        if client is not None and not getattr(client, "is_closed", False):
            await client.aclose()


def _register_exception_handlers(application: FastAPI) -> None:
    @application.exception_handler(StarletteHTTPException)
    async def http_exception_handler(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        request_id = get_request_id(request)
        detail = exc.detail
        message = detail if isinstance(detail, str) else "Request failed."
        return JSONResponse(
            status_code=exc.status_code,
            content=build_error_payload(
                code=status_code_to_error_code(exc.status_code),
                message=message,
                detail=detail,
                request_id=request_id,
            ),
            headers=exc.headers,
        )

    @application.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        request_id = get_request_id(request)
        errors = jsonable_encoder(exc.errors())
        return JSONResponse(
            status_code=422,
            content=build_error_payload(
                code="validation_error",
                message="Request validation failed.",
                detail=errors,
                request_id=request_id,
            ),
        )

    @application.exception_handler(Exception)
    async def unhandled_exception_handler(
        request: Request, exc: Exception
    ) -> JSONResponse:
        request_id = get_request_id(request)
        error_logger.error(
            "unhandled_exception request_id=%s method=%s path=%s error_type=%s",
            request_id,
            request.method,
            request.url.path,
            type(exc).__name__,
        )
        return JSONResponse(
            status_code=500,
            content=build_error_payload(
                code="internal_server_error",
                message="An unexpected internal server error occurred.",
                detail="An unexpected internal server error occurred.",
                request_id=request_id,
            ),
        )


def create_app(
    settings: Settings | None = None,
    *,
    supplemental_understanding_provider: StudentUnderstandingProvider | None = None,
    understanding_timeout_seconds: float = 5.0,
) -> FastAPI:
    boot_settings = settings or get_settings()
    # Non-replaceable M4.1 deterministic baseline; supplemental_understanding_provider
    # defaults to None in production and can only augment via Layer 4 validation.
    deterministic_understanding_provider = DeterministicUnderstandingProvider()

    application = FastAPI(
        title="Skinfo AI API",
        description="Profile-aware opportunity analysis and evidence-backed research.",
        version=APP_VERSION,
        lifespan=_app_lifespan,
    )
    application.state.http_client = None
    application.state.rate_limiter = SlidingWindowRateLimiter()
    application.state.deterministic_understanding_provider = deterministic_understanding_provider
    application.state.supplemental_understanding_provider = supplemental_understanding_provider

    # Middleware onion (last added = outermost):
    # RequestContextMiddleware -> CORSMiddleware -> RequestSizeLimitMiddleware -> FastAPI routes
    application.add_middleware(
        RequestSizeLimitMiddleware,
        max_body_bytes=boot_settings.max_request_body_bytes if settings is not None else None,
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=list(boot_settings.cors_allow_origins),
        allow_credentials=boot_settings.cors_allow_credentials,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "Authorization", "Accept", "X-Request-ID"],
        expose_headers=[
            "Retry-After",
            "X-Request-ID",
            "X-RateLimit-Limit",
            "X-RateLimit-Remaining",
        ],
    )
    application.add_middleware(RequestContextMiddleware)

    _register_exception_handlers(application)

    limit_recommendations = make_rate_limit_dependency(
        "recommendations", lambda cfg: cfg.rate_limit_recommendations_per_min
    )
    limit_research = make_rate_limit_dependency(
        "research", lambda cfg: cfg.rate_limit_research_per_min
    )
    limit_evaluate = make_rate_limit_dependency(
        "evaluate", lambda cfg: cfg.rate_limit_evaluate_per_min
    )
    limit_discovery = make_rate_limit_dependency(
        "discovery", lambda cfg: cfg.rate_limit_discovery_per_min
    )

    @application.get("/api/v1/health", response_model=HealthResponse)
    async def health() -> HealthResponse:
        cfg = get_settings()
        return HealthResponse(
            status="ok",
            version=APP_VERSION,
            llmConfigured=cfg.llm_configured,
            researchConfigured=cfg.research_configured,
            researchProvider=cfg.research_provider if cfg.research_configured else None,
            mode="llm-assisted" if cfg.llm_configured else "transparent-rules",
        )

    @application.post(
        "/api/v1/recommendations",
        response_model=RecommendationsResponse,
        dependencies=[Depends(limit_recommendations)],
    )
    async def recommendations(
        request: RecommendationRequest,
        raw_request: Request,
    ) -> RecommendationsResponse:
        cfg = get_settings()
        profile_dict = request.profile.model_dump()
        signals = _profile_signals(profile_dict)

        opportunity_dicts = [
            item.model_dump(exclude_none=True) for item in request.opportunities
        ]
        ranked = [_score_opportunity(x, signals) for x in opportunity_dicts]
        ranked.sort(key=lambda x: x["fitScore"], reverse=True)

        ranked, used_llm = await enrich_recommendations_with_llm(
            profile_dict,
            ranked,
            cfg,
            http_client=_get_shared_http_client(raw_request),
        )

        return RecommendationsResponse.model_validate(
            {
                "mode": "llm-assisted" if used_llm else "transparent-rules",
                "disclaimer": (
                    "Recommendations are exploratory suggestions, not guarantees. "
                    "Market research and source verification are not included in this recommendation response."
                ),
                "recommendations": ranked,
            }
        )

    @application.post(
        "/api/v1/research/search",
        response_model=ResearchSearchResponse,
        dependencies=[Depends(limit_research)],
    )
    async def research_search(
        request: ResearchRequest,
        raw_request: Request,
    ) -> ResearchSearchResponse:
        cfg = get_settings()
        if not cfg.research_enabled or not cfg.research_api_key:
            raise HTTPException(
                status_code=503,
                detail="Live research is not configured. Set RESEARCH_ENABLED=true and add a server-side RESEARCH_API_KEY.",
            )
        if cfg.research_provider != "tavily":
            raise HTTPException(
                status_code=503,
                detail=f"Unsupported research provider: {cfg.research_provider}",
            )
        provider = TavilyResearchProvider(
            cfg.research_api_key,
            cfg.research_base_url,
            cfg.research_timeout,
            client=_get_shared_http_client(raw_request),
        )
        try:
            sources = await provider.search(
                request.query,
                request.max_results,
                request.topic,
                request.time_range,
            )
        except httpx.TimeoutException:
            raise HTTPException(
                status_code=504,
                detail="The research provider timed out. Try again shortly.",
            )
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in (401, 403):
                detail = "The research provider rejected the API key. Check RESEARCH_API_KEY."
            elif exc.response.status_code == 429:
                detail = "The research provider rate limit or quota was reached. Check your provider usage."
            else:
                detail = f"The research provider returned HTTP {exc.response.status_code}."
            raise HTTPException(status_code=502, detail=detail)
        except (httpx.HTTPError, ResearchProviderError):
            raise HTTPException(
                status_code=502,
                detail="The research provider could not complete this search.",
            )
        return ResearchSearchResponse.model_validate(
            {
                "status": "ok",
                "provider": cfg.research_provider,
                "query": request.query,
                "sources": sources,
                "evidence_note": (
                    "These are retrieved source snippets, not verified conclusions. "
                    "Claims about demand, competition, revenue or career outcomes require further source review and cross-checking."
                ),
            }
        )

    @application.post(
        "/api/v1/research/evaluate",
        response_model=EvidenceEvaluationResponse,
        dependencies=[Depends(limit_evaluate)],
    )
    async def research_evaluate(
        request: EvidenceEvaluationRequest,
    ) -> EvidenceEvaluationResponse:
        raw_sources = [src.model_dump(exclude_none=True) for src in request.sources]
        report = evaluate_evidence(query=request.query, raw_sources=raw_sources)
        return EvidenceEvaluationResponse.model_validate(report.model_dump())

    @application.post(
        "/api/v1/discovery/directions",
        response_model=DiscoveryResponse,
        dependencies=[Depends(limit_discovery)],
    )
    async def discovery_directions(request: DiscoveryRequest) -> DiscoveryResponse:
        try:
            if discover_directions is not _DEFAULT_DISCOVER_DIRECTIONS:
                payload = discover_directions(
                    request.profile.model_dump(),
                    max_directions=request.maxDirections,
                    signals_fn=_profile_signals,
                    score_fn=_score_opportunity,
                )
            else:
                payload = await discover_directions_with_providers(
                    request.profile.model_dump(),
                    max_directions=request.maxDirections,
                    deterministic_provider=deterministic_understanding_provider,
                    supplemental_provider=supplemental_understanding_provider,
                    timeout_seconds=understanding_timeout_seconds,
                    score_fn=_score_opportunity,
                )
            return DiscoveryResponse.model_validate(payload)
        except CatalogLoadError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    return application


app = create_app()
