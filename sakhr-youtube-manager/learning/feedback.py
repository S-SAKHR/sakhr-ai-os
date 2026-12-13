"""Learning loop boundary stub for Milestone 1."""

from pydantic import BaseModel, ConfigDict, Field


class PerformanceObservation(BaseModel):
    """Placeholder contract for post-publish metrics in future milestones."""

    model_config = ConfigDict(extra="forbid")

    job_id: str
    retention_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    ctr_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    notes: str = "Milestone 1 stub; no live YouTube analytics collected."
