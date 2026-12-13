"""Design Studio token & theme persistence routes."""

from __future__ import annotations

from fastapi import APIRouter, Query, Request

from core.contracts import utc_now
from core.os_contracts import DesignProfile, DesignProfileUpdateRequest, DesignTokens

router = APIRouter(prefix="/api/v1/design", tags=["design-studio"])


def _default_design_profile(profile_id: str = "default") -> DesignProfile:
    return DesignProfile(
        profile_id=profile_id,
        name="SAKHR Hybrid Midnight",
        theme_mode="command-midnight",
        tokens=DesignTokens(),
        updated_by="system_default",
    )


@router.get("/profile", response_model=DesignProfile)
async def get_design_profile(
    request: Request,
    profile_id: str = Query(default="default", min_length=1, max_length=64),
) -> DesignProfile:
    """Retrieve persisted DesignProfile or return the default Command Midnight tokens."""
    repo = request.app.state.repository
    stored = repo.get_design_profile(profile_id)
    return stored if stored is not None else _default_design_profile(profile_id)


@router.put("/profile", response_model=DesignProfile)
async def update_design_profile(
    payload: DesignProfileUpdateRequest,
    request: Request,
) -> DesignProfile:
    """Persist updated Design Studio tokens and theme mode."""
    repo = request.app.state.repository
    operator = getattr(request.state, "operator", None)
    updated_by = payload.updated_by or (operator.operator_id if operator else "operator")
    profile = DesignProfile(
        profile_id=payload.profile_id,
        name=payload.name,
        theme_mode=payload.theme_mode,
        tokens=payload.tokens,
        updated_by=updated_by,
        updated_at=utc_now(),
    )
    return repo.save_design_profile(profile)
