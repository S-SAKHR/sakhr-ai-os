"""System readiness & capabilities endpoint for sakhr-youtube-manager."""

from __future__ import annotations

from fastapi import APIRouter, Request

from core.capabilities import SystemCapabilitiesResponse, evaluate_manager_capabilities

router = APIRouter(prefix="/api/v1/system", tags=["system"])


@router.get("/capabilities", response_model=SystemCapabilitiesResponse)
async def get_system_capabilities(request: Request) -> SystemCapabilitiesResponse:
    """Report real-time LIVE, CREDENTIALS_REQUIRED, or EXTERNAL_GPU_REQUIRED status."""
    return evaluate_manager_capabilities(request.app.state.settings)
