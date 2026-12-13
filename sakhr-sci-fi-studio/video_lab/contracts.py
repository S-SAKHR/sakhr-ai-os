"""Video Lab boundary contracts (Milestone 1 stub: no GPU diffusion pipelines)."""

from pydantic import BaseModel, ConfigDict, Field


class VideoLabCapability(BaseModel):
    """Explicit capability declaration for Milestone 1 boundary checks."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    reason: str = Field(
        default="Disabled in Milestone 1 ($0 budget; lightweight local development without GPU diffusion)."
    )
