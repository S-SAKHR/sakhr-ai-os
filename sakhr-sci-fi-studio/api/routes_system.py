"""System readiness, capabilities, and AI provider health probe endpoints."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request

from core.capabilities import SystemCapabilitiesResponse, evaluate_studio_capabilities
from core.providers.base import ProviderHealthResult

router = APIRouter(prefix="/api/v1/system", tags=["system"])


@router.get("/capabilities", response_model=SystemCapabilitiesResponse)
async def get_system_capabilities(request: Request) -> SystemCapabilitiesResponse:
    """Report real-time LIVE, CREDENTIALS_REQUIRED, or EXTERNAL_GPU_REQUIRED status."""
    settings = request.app.state.settings
    cloud_storage = request.app.state.cloud_storage
    provider_registry = getattr(request.app.state, "provider_registry", None)
    return evaluate_studio_capabilities(
        settings,
        cloud_storage_configured=cloud_storage.is_cloud_configured,
        provider_registry=provider_registry,
    )


@router.get("/providers", response_model=list[ProviderHealthResult])
async def list_providers(request: Request) -> list[ProviderHealthResult]:
    """List all registered AI provider adapters with honest configuration status."""
    return request.app.state.provider_registry.list_providers()


@router.post("/providers/{provider_id}/health", response_model=ProviderHealthResult)
async def check_provider_health(
    provider_id: str,
    request: Request,
    probe_remote: bool = Query(default=True),
) -> ProviderHealthResult:
    """Test configuration & optional live connectivity for an AI provider (never simulates success)."""
    registry = request.app.state.provider_registry
    transport = getattr(request.app.state, "provider_http_transport", None)
    try:
        return await registry.check_provider_health(
            provider_id,
            probe_remote=probe_remote,
            transport=transport,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
