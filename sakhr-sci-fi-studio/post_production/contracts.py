"""Post-Production boundary contracts (Milestone 1 stub)."""

from pydantic import BaseModel, ConfigDict, Field


class PostProductionCapability(BaseModel):
    """Explicit capability declaration for Milestone 1 boundary checks."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    reason: str = Field(
        default="Disabled in Milestone 1 (assembly/rendering deferred until media generation)."
    )
