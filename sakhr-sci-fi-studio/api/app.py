"""FastAPI application factory for sakhr-sci-fi-studio."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from agents.eng_agent import SoftwareEngineeringAgent
from api.routes_auth import router as auth_router
from api.routes_console import CONSOLE_DIR, router as console_router
from api.routes_creative import router as creative_router
from api.routes_design import router as design_router
from api.routes_health import router as health_router
from api.routes_jobs import router as jobs_router
from api.routes_library import router as library_router
from api.routes_models import router as models_router
from api.routes_production import router as production_router
from api.routes_research import router as research_router
from api.routes_system import router as system_router
from api.routes_workflows import router as workflows_router
from core.auth import attach_operator_auth_middleware, resolve_jwt_secret
from core.cloud_storage import CloudStorageService
from core.config import StudioSettings
from core.llm import LLMProvider, build_llm_provider
from core.models_registry import ModelRegistry
from core.orchestrator import ProductionOrchestrator
from core.providers.registry import AIProviderRegistry
from core.sandbox_guard import SandboxGuard
from creative_studio.pipeline import CreativePipeline
from memory.factory import create_studio_repository
from workers.bundle_runner import ProductionBundleService
from workers.job_runner import build_creative_job_handler


def create_app(
    settings: StudioSettings | None = None,
    llm_provider: LLMProvider | None = None,
) -> FastAPI:
    """Construct and wire the sakhr-sci-fi-studio FastAPI modular monolith."""
    cfg = settings or StudioSettings()
    repository = create_studio_repository(cfg)
    llm = llm_provider or build_llm_provider(cfg)
    registry = ModelRegistry()
    pipeline = CreativePipeline(llm=llm, repository=repository)
    handler = build_creative_job_handler(pipeline)
    orchestrator = ProductionOrchestrator(
        repository=repository,
        handler=handler,
        max_attempts=cfg.max_job_attempts,
        base_delay_seconds=cfg.retry_base_delay_seconds,
    )
    bundle_service = ProductionBundleService(
        repository=repository,
        creative_pipeline=pipeline,
        model_registry=registry,
    )
    repo_root = Path(__file__).resolve().parents[1]
    eng_guard = SandboxGuard(repo_root)
    eng_agent = SoftwareEngineeringAgent(guard=eng_guard, repository=repository)
    cloud_storage = CloudStorageService(cfg)
    provider_registry = AIProviderRegistry(cfg)
    jwt_secret = resolve_jwt_secret(cfg.jwt_secret, cfg.env)

    app = FastAPI(
        title="SAKHR Sci-Fi Studio",
        version="0.3.0",
        description="Cloud-first modular monolith for sci-fi narrative engineering, media library, workflows, and orchestration.",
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

    app.state.settings = cfg
    app.state.repository = repository
    app.state.model_registry = registry
    app.state.creative_pipeline = pipeline
    app.state.orchestrator = orchestrator
    app.state.bundle_service = bundle_service
    app.state.eng_guard = eng_guard
    app.state.eng_agent = eng_agent
    app.state.cloud_storage = cloud_storage
    app.state.provider_registry = provider_registry
    app.state.jwt_secret = jwt_secret

    app.include_router(health_router)
    app.include_router(auth_router)
    app.include_router(system_router)
    app.include_router(models_router)
    app.include_router(creative_router)
    app.include_router(jobs_router)
    app.include_router(production_router)
    app.include_router(library_router)
    app.include_router(design_router)
    app.include_router(research_router)
    app.include_router(workflows_router)
    app.include_router(console_router)
    if Path(CONSOLE_DIR).exists():
        app.mount("/console/static", StaticFiles(directory=str(CONSOLE_DIR)), name="studio-console-static")

    @app.get("/", include_in_schema=False)
    def root_redirect() -> RedirectResponse:
        return RedirectResponse(url="/console")

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon() -> Response:
        return Response(status_code=204)

    return app


app = create_app()
