"""Health check routes for sakhr-sci-fi-studio."""

from fastapi import APIRouter

router = APIRouter(tags=["health"])


@router.get("/health")
@router.get("/api/v1/health")
async def health_check() -> dict[str, str]:
    """Return service liveness metadata."""
    return {"status": "ok", "service": "sakhr-sci-fi-studio", "milestone": "1"}
