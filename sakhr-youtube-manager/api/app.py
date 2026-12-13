"""FastAPI application factory for sakhr-youtube-manager."""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from agents.analytics import AnalyticsAgent
from agents.growth_strategist import GrowthStrategistAgent
from agents.publishing import PublishingAgent
from agents.video_production import VideoProductionAgent
from agents.youtube_manager import YouTubeManagerAgent
from api.routes_auth import router as auth_router
from api.routes_console import CONSOLE_DIR, router as console_router
from api.routes_health import router as health_router
from api.routes_production import router as production_router
from api.routes_strategy import router as strategy_router
from api.routes_system import router as system_router
from api.routes_youtube import router as youtube_router
from core.auth import (
    attach_operator_auth_middleware,
    issue_operator_jwt,
    resolve_jwt_secret,
)
from core.config import ManagerSettings
from core.llm import LLMProvider, build_llm_provider
from core.security import TokenVault
from intelligence.pipeline import IntelligencePipeline
from memory.factory import create_manager_repository
from production_client.client import AsyncProductionClient
from youtube_api.client import GoogleYouTubeClient, SandboxYouTubeClient, YouTubeClientProtocol
from youtube_api.oauth import YouTubeOAuthManager
from youtube_api.quotas import QuotaTracker
from youtube_api.sandbox_adapter import YouTubeSandboxAdapter


def create_app(
    settings: ManagerSettings | None = None,
    llm_provider: LLMProvider | None = None,
    production_client: AsyncProductionClient | None = None,
) -> FastAPI:
    """Construct and wire the sakhr-youtube-manager FastAPI modular monolith."""
    cfg = settings or ManagerSettings()
    jwt_secret = resolve_jwt_secret(cfg.jwt_secret, cfg.env)
    repository = create_manager_repository(cfg)
    llm = llm_provider or build_llm_provider(cfg)
    pipeline = IntelligencePipeline(llm=llm, repository=repository)
    client = production_client or AsyncProductionClient(
        base_url=cfg.normalized_studio_base_url,
        timeout=cfg.studio_timeout_seconds,
        token_provider=(
            (
                lambda: issue_operator_jwt(
                    operator_id="sakhr-youtube-manager",
                    secret=jwt_secret,
                    role="operator",
                    ttl_seconds=300,
                )[0]
            )
            if cfg.effective_require_auth
            else None
        ),
    )
    youtube_adapter = YouTubeSandboxAdapter(live_publish_enabled=cfg.is_live_youtube_allowed)
    video_production_agent = VideoProductionAgent(
        client=client,
        sandbox_adapter=youtube_adapter,
        repository=repository,
    )

    vault = TokenVault(cfg.token_vault_key)
    oauth_manager = YouTubeOAuthManager(
        repository=repository,
        vault=vault,
        client_id=cfg.youtube_client_id,
        client_secret=cfg.youtube_client_secret,
        redirect_uri=cfg.youtube_redirect_uri,
        live_mode=cfg.is_live_youtube_allowed,
    )
    quota_tracker = QuotaTracker(repository=repository)
    youtube_client: YouTubeClientProtocol = (
        GoogleYouTubeClient(
            oauth_manager=oauth_manager,
            quota_tracker=quota_tracker,
            live_mode=True,
        )
        if cfg.is_live_youtube_allowed
        else SandboxYouTubeClient(repository=repository, quota_tracker=quota_tracker)
    )
    publishing_agent = PublishingAgent(
        repository=repository,
        youtube_client=youtube_client,
    )
    analytics_agent = AnalyticsAgent(
        repository=repository,
        youtube_client=youtube_client,
    )
    growth_strategist = GrowthStrategistAgent(repository=repository)
    youtube_manager_agent = YouTubeManagerAgent(
        repository=repository,
        intelligence_pipeline=pipeline,
        production_client=client,
        publishing_agent=publishing_agent,
        analytics_agent=analytics_agent,
        growth_strategist=growth_strategist,
    )

    app = FastAPI(
        title="SAKHR YouTube Manager",
        version="0.4.0",
        description="Cloud-first modular monolith for YouTube intelligence, encrypted OAuth ops, publishing, and learning.",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.parsed_cors_origins(),
        allow_origin_regex=cfg.cors_origin_regex,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    attach_operator_auth_middleware(
        app,
        require_auth=cfg.effective_require_auth,
        jwt_secret=jwt_secret,
    )
    app.state.jwt_secret = jwt_secret
    app.state.settings = cfg
    app.state.repository = repository
    app.state.intelligence_pipeline = pipeline
    app.state.production_client = client
    app.state.youtube_adapter = youtube_adapter
    app.state.video_production_agent = video_production_agent
    app.state.token_vault = vault
    app.state.oauth_manager = oauth_manager
    app.state.quota_tracker = quota_tracker
    app.state.youtube_client = youtube_client
    app.state.publishing_agent = publishing_agent
    app.state.analytics_agent = analytics_agent
    app.state.growth_strategist = growth_strategist
    app.state.youtube_manager_agent = youtube_manager_agent


    app.include_router(health_router)
    app.include_router(auth_router)
    app.include_router(system_router)
    app.include_router(strategy_router)
    app.include_router(production_router)
    app.include_router(youtube_router)
    app.include_router(console_router)
    if Path(CONSOLE_DIR).exists():
        app.mount("/console/static", StaticFiles(directory=str(CONSOLE_DIR)), name="console_static")

    @app.get("/", include_in_schema=False)
    def root_redirect():
        return RedirectResponse(url="/console")

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon():
        return Response(status_code=204)

    return app


app = create_app()

